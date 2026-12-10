"""The terminal, for chat mode.

`run` needs no keyboard: one task in, one folder out. Chat does, and a plain
`input()` is not enough for it. Three things are different here:

  * Reading a message never blocks for good. Between key presses the reader
    looks at the abort flag, so a watchdog alarm can end the session while you
    are away from the keyboard, and it calls `idle` so the session can give
    the GPU back after a long pause.
  * A pasted block of several lines arrives as ONE message. A paste delivers
    its characters faster than anyone types, so an Enter that is followed by
    more input within a few hundredths of a second is part of the text.
  * While the model works, Esc stops its turn. Ctrl+C is not used for that:
    it means "end everything", as in `run`. Esc is an ordinary key, read by
    this process alone.

Everything that came from the model passes through `visible` (textsafe.py)
on its way to the screen, so text the model wrote cannot repaint the
terminal, move the cursor or set the clipboard. `write` is the only way the
rest of the harness prints in a chat, and it does that for every caller.
`_raw` is used in this file only, for the echo of your own key presses, for
line breaks and for the marker in front of a continued line.
"""
from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import time
import unicodedata
from typing import Any, Callable, Protocol, TextIO

from .textsafe import visible

POLL_S = 0.03           # how often the keyboard and the abort flag are looked at
PASTE_GAP_S = 0.03      # an Enter followed by more input this soon belongs to a paste
CONTINUATION = "  | "   # shown in front of the 2nd, 3rd ... line of one message

STYLES = {
    "dim": "\x1b[2m",        # thinking, tool output, the status line
    "you": "\x1b[1;36m",     # the prompt
    "tool": "\x1b[33m",      # the line that says which tool was called
    "bad": "\x1b[31m",       # a failed call, a refusal by the harness
    "note": "\x1b[35m",      # the harness speaking
}
RESET = "\x1b[0m"


class Console(Protocol):
    def read_message(self, prompt: str, abort: threading.Event,
                     idle: Callable[[float], bool] | None = None) -> str | None: ...

    def escape_pressed(self) -> bool: ...

    def write(self, text: str, style: str = "") -> None: ...


def _ansi_works(out: TextIO) -> bool:
    """Colours only where they will be drawn as colours, and never into a file or a pipe."""
    if os.environ.get("NO_COLOR") or not getattr(out, "isatty", lambda: False)():
        return False
    if sys.platform != "win32":
        return True
    try:
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)                # the screen
        mode = ctypes.c_ulong()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))   # "understand escape codes"
    except (OSError, AttributeError, ValueError):
        return False


def _columns(text: str) -> int:
    """How many screen columns `text` takes (for Backspace). Wide characters and emoji take two."""
    return sum(2 if (unicodedata.east_asian_width(c) in "WF" or ord(c) > 0xFFFF) else 1 for c in text)


# ---- one question to the Windows console that `msvcrt` cannot answer ------------------------------
class _KeyEvent(ctypes.Structure):
    _fields_ = [("bKeyDown", ctypes.c_int), ("wRepeatCount", ctypes.c_ushort), ("wVirtualKeyCode", ctypes.c_ushort),
                ("wVirtualScanCode", ctypes.c_ushort), ("UnicodeChar", ctypes.c_wchar),
                ("dwControlKeyState", ctypes.c_ulong)]


class _InputRecord(ctypes.Structure):
    _fields_ = [("EventType", ctypes.c_ushort), ("KeyEvent", _KeyEvent)]


# The keys `getwch` announces with 0xE0: Page Up/Down, End, Home, the four arrows, Insert, Delete, F11, F12.
_PREFIXED_KEYS = (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x7A, 0x7B)
_kernel32: Any = None


def _console_next_is_text() -> bool | None:
    """Is the key press that waits in the console's input buffer a character (True) or a key
    without one, such as an arrow (False)? None when that cannot be told.

    Needed for one letter. `getwch` announces an arrow or function key with the code 0xE0 and
    sends a second code after it. 0xE0 is also the letter "à". Only the console's own record of
    the key press says which of the two it is.
    """
    global _kernel32
    try:
        if _kernel32 is None:
            _kernel32 = ctypes.WinDLL("kernel32")          # an own handle: its settings stay ours
            _kernel32.GetStdHandle.restype = ctypes.c_void_p
            _kernel32.PeekConsoleInputW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_InputRecord), ctypes.c_ulong,
                                                    ctypes.POINTER(ctypes.c_ulong)]
        records = (_InputRecord * 16)()
        got = ctypes.c_ulong()
        if not _kernel32.PeekConsoleInputW(_kernel32.GetStdHandle(-10), records, 16, ctypes.byref(got)):
            return None
        for rec in records[:got.value]:
            if rec.EventType == 1 and rec.KeyEvent.bKeyDown:
                if rec.KeyEvent.UnicodeChar != "\x00":
                    return True
                if rec.KeyEvent.wVirtualKeyCode in _PREFIXED_KEYS:
                    return False
                # Any other key without a character (Shift, a dead key such as
                # the accent of a US-International layout) decides nothing.
        return None
    except (OSError, AttributeError, ValueError):
        return None


class _Screen:
    """The writing half, shared by both consoles."""

    def __init__(self, out: TextIO | None = None):
        self.out = out or sys.stdout
        try:
            self.out.reconfigure(encoding="utf-8", errors="replace")   # type: ignore[union-attr]
        except (AttributeError, ValueError, OSError):
            pass
        self.color = _ansi_works(self.out)

    def _raw(self, text: str) -> None:
        self.out.write(text)
        self.out.flush()

    def write(self, text: str, style: str = "") -> None:
        text = visible(text)
        if style and self.color and text:
            # The colour is switched off before every line break and on again
            # after it, so a scrolled-off line can never leave the rest tinted.
            code = STYLES[style]
            text = code + text.replace("\n", RESET + "\n" + code) + RESET
        self._raw(text)


class KeyConsole(_Screen):
    """A Windows console, read one key at a time."""

    def __init__(self, out: TextIO | None = None, keys: Any = None):
        super().__init__(out)
        if keys is None:
            import msvcrt                                  # Windows only; tests pass a fake
            keys = msvcrt
            self._next_is_text: Callable[[], bool | None] = _console_next_is_text
        else:
            self._next_is_text = getattr(keys, "next_is_text", lambda: None)
        self._keys = keys

    def _more_within(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if self._keys.kbhit():
                return True
            time.sleep(0.002)
        return bool(self._keys.kbhit())

    def _key(self) -> str:
        """The next key as text, or "" for a key that is not text (an arrow, F5, half an emoji)."""
        is_text = self._next_is_text()
        ch = self._keys.getwch()
        if ch == "\x00" or (ch == "\xe0" and is_text is False):
            # An arrow or function key: both of its codes are dropped. The second
            # one is already waiting inside `getwch`, where `kbhit` does not see
            # it (found on a real console, 2026-12-10), so it is fetched without
            # asking. 0xE0 is taken for such a key only when the console's own
            # record says so. When nothing says what it was, it is the letter
            # "à": a letter must never be lost, and never swallow the key after
            # it (review G, N6).
            self._keys.getwch()
            return ""
        if "\ud800" <= ch <= "\udbff":
            # A character outside the first 65,536 arrives in two halves.
            if not self._more_within(0.05):
                return ""
            ch = (ch + self._keys.getwch()).encode("utf-16", "surrogatepass").decode("utf-16", "replace")
        return ch

    def read_message(self, prompt: str, abort: threading.Event,
                     idle: Callable[[float], bool] | None = None) -> str | None:
        """One message from the person, or None when the session has to end.

        `idle` is called again and again while nothing is typed, with the
        number of seconds since the last key press. It returns True if it
        wrote to the screen.
        """
        try:
            return self._read(prompt, abort, idle)
        except KeyboardInterrupt:
            self._raw("\n")                # what is printed next starts on a line of its own
            raise

    def _read(self, prompt: str, abort: threading.Event, idle: Callable[[float], bool] | None) -> str | None:
        self.write(prompt, "you")
        buf: list[str] = []
        quiet_since = time.monotonic()
        after_enter = False      # the last key was an Enter inside a paste: a "\n" right behind it is its other half
        by_backslash = False     # the line break at the end of `buf` was made by "\" then Enter

        def line_break() -> None:
            buf.append("\n")
            self._raw("\n" + CONTINUATION)

        while True:
            if abort.is_set():
                self._raw("\n")
                return None
            if not self._keys.kbhit():
                if idle is not None and idle(time.monotonic() - quiet_since):
                    # It printed something. Show the prompt again, with what was typed so far.
                    self.write(prompt, "you")
                    self._raw("".join(buf).replace("\n", "\n" + CONTINUATION))
                time.sleep(POLL_S)
                continue
            ch = self._key()
            quiet_since = time.monotonic()
            was_after_enter, after_enter = after_enter, False
            if ch == "":
                continue
            if ch == "\x03":
                raise KeyboardInterrupt    # Ctrl+C normally arrives as a signal; as a character it means the same
            if ch == "\n":
                # Ctrl+Enter or Ctrl+J: a line break typed by hand. Straight after
                # a pasted Enter it is the second half of a Windows line end.
                if not was_after_enter:
                    line_break()
                    by_backslash = False
                continue
            if ch == "\r":
                if self._more_within(PASTE_GAP_S):
                    # More input is already waiting: this Enter is inside a paste.
                    # The text is taken as it is, also a "\" in front of the Enter.
                    line_break()
                    after_enter, by_backslash = True, False
                    continue
                if buf and buf[-1] == "\\":
                    buf.pop()              # "\" then Enter, typed: a line break
                    self._raw("\b \b")
                    line_break()
                    by_backslash = True
                    continue
                if by_backslash and buf and buf[-1] == "\n":
                    # "\" then Enter, and Enter again on the empty line: the "\"
                    # was the end of the message (a Windows path), not a line break.
                    buf[-1] = "\\"
                self._raw("\n")
                text = "".join(buf).strip()
                if text:
                    return text
                buf.clear()                # an empty line sends nothing
                by_backslash = False
                self.write(prompt, "you")
                continue
            if ch in ("\x08", "\x7f"):
                # Backspace stops at a line break: taking back a whole pasted
                # line would need the cursor moved up, and Esc clears it anyway.
                if buf and buf[-1] != "\n":
                    self._raw("\b \b" * _columns(buf.pop()))
                continue
            if ch == "\x1b":
                if self._more_within(PASTE_GAP_S):
                    continue               # inside pasted text (copied from a coloured terminal): dropped
                if buf:                    # Esc while typing: throw the message away
                    buf.clear()
                    by_backslash = False
                    self._raw("\n")
                    self.write("(cleared)\n", "dim")
                    self.write(prompt, "you")
                continue
            if ch in ("\x04", "\x1a") and not buf:
                self._raw("\n")
                return None                # Ctrl+D or Ctrl+Z on an empty line: leave
            if ch == "\t":
                ch = "    "
            if ch.isprintable():
                buf.append(ch)
                self._raw(ch)
                by_backslash = False

    def escape_pressed(self) -> bool:
        """True if Esc was pressed since the last look. Other keys typed meanwhile are thrown away."""
        hit = False
        while self._keys.kbhit():
            ch = self._key()
            if ch == "\x1b":
                hit = True
            elif ch == "\x03":
                raise KeyboardInterrupt
        return hit


class LineConsole(_Screen):
    """Input that is not a keyboard (a file, a pipe, a test): one line is one message.

    There is no Esc here, because a pipe has none. The end of the input ends
    the session. The lines are read by a helper thread, so that a pipe which
    stays open and silent cannot keep this from seeing the abort flag, and
    `idle` is told how long no line has arrived, as the key reader tells it
    how long no key was pressed.
    """

    def __init__(self, out: TextIO | None = None, source: TextIO | None = None):
        super().__init__(out)
        self._source = source or sys.stdin
        self._lines: queue.Queue[str | None] = queue.Queue()
        self._reader: threading.Thread | None = None

    def _pump(self) -> None:
        try:
            for line in iter(self._source.readline, ""):
                self._lines.put(line)
        except (OSError, ValueError):
            pass
        self._lines.put(None)              # the end of the input

    def read_message(self, prompt: str, abort: threading.Event,
                     idle: Callable[[float], bool] | None = None) -> str | None:
        if self._reader is None:
            self._reader = threading.Thread(target=self._pump, daemon=True, name="paddock-chat-input")
            self._reader.start()
        waiting_since = time.monotonic()
        while True:
            self.write(prompt, "you")
            while True:
                if abort.is_set():
                    self._raw("\n")
                    return None
                try:
                    line = self._lines.get(timeout=0.1)
                    break
                except queue.Empty:
                    if idle is not None and idle(time.monotonic() - waiting_since):
                        self.write(prompt, "you")       # it wrote something: show the prompt again
                    continue
            if line is None:
                self._lines.put(None)      # the end stays the end, also when asked again
                self._raw("\n")
                return None
            text = line.strip()
            self._raw(visible(text) + "\n")     # echo it: a piped line is not shown by any terminal
            if text:
                return text

    def escape_pressed(self) -> bool:
        return False


def make_console() -> Console:
    """The key-by-key console when a person is at a Windows terminal, the line reader otherwise."""
    if sys.platform == "win32" and sys.stdin is not None and sys.stdin.isatty():
        return KeyConsole()
    return LineConsole()
