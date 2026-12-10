"""Drives child.py through a real console without touching the desktop.

This process is started with a hidden console of its own. It puts key events
into THAT console's input buffer (WriteConsoleInputW) and sends Ctrl+C to
THAT console's processes only. No keyboard input is synthesized for the
desktop and nothing on the screen is captured: the only thing read back is
the text of this hidden console's own buffer.
"""
import ctypes
import ctypes.wintypes as w
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results.jsonl")
SCREEN = os.path.join(HERE, "screen.txt")
DRIVER_LOG = os.path.join(HERE, "driver.log")

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)


class KEY_EVENT_RECORD(ctypes.Structure):
    _fields_ = [("bKeyDown", w.BOOL), ("wRepeatCount", w.WORD), ("wVirtualKeyCode", w.WORD),
                ("wVirtualScanCode", w.WORD), ("UnicodeChar", w.WCHAR), ("dwControlKeyState", w.DWORD)]


class _EVENT(ctypes.Union):
    _fields_ = [("KeyEvent", KEY_EVENT_RECORD), ("pad", ctypes.c_byte * 16)]


class INPUT_RECORD(ctypes.Structure):
    _fields_ = [("EventType", w.WORD), ("Event", _EVENT)]


class COORD(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


class SMALL_RECT(ctypes.Structure):
    _fields_ = [("Left", ctypes.c_short), ("Top", ctypes.c_short), ("Right", ctypes.c_short),
                ("Bottom", ctypes.c_short)]


class CSBI(ctypes.Structure):
    _fields_ = [("dwSize", COORD), ("dwCursorPosition", COORD), ("wAttributes", w.WORD),
                ("srWindow", SMALL_RECT), ("dwMaximumWindowSize", COORD)]


k32.CreateFileW.restype = w.HANDLE
k32.CreateFileW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
k32.WriteConsoleInputW.argtypes = [w.HANDLE, ctypes.POINTER(INPUT_RECORD), w.DWORD, ctypes.POINTER(w.DWORD)]
k32.ReadConsoleOutputCharacterW.argtypes = [w.HANDLE, w.LPWSTR, w.DWORD, COORD, ctypes.POINTER(w.DWORD)]
k32.GetConsoleScreenBufferInfo.argtypes = [w.HANDLE, ctypes.POINTER(CSBI)]

GENERIC_RW, SHARE_RW, OPEN_EXISTING = 0x80000000 | 0x40000000, 0x1 | 0x2, 3
ENHANCED_KEY, LEFT_CTRL = 0x0100, 0x0008


def log(text):
    with open(DRIVER_LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')} {text}\n")


def conin():
    return k32.CreateFileW("CONIN$", GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)


def key(char="", vk=0, scan=0, flags=0):
    """One key press: a down record and an up record."""
    if char and not vk:
        vk = u32.VkKeyScanW(ord(char)) & 0xFF
    if vk and not scan:
        scan = u32.MapVirtualKeyW(vk, 0)
    out = []
    for down in (True, False):
        rec = INPUT_RECORD()
        rec.EventType = 1
        rec.Event.KeyEvent = KEY_EVENT_RECORD(down, 1, vk, scan, char or "\x00", flags)
        out.append(rec)
    return out


ENTER = lambda: key("\r", vk=0x0D)            # noqa: E731
ESC = lambda: key("\x1b", vk=0x1B)            # noqa: E731
BACKSPACE = lambda: key("\x08", vk=0x08)      # noqa: E731
UP = lambda: key("", vk=0x26, scan=0x48, flags=ENHANCED_KEY)   # noqa: E731


def text(chars):
    out = []
    for ch in chars:
        out += ENTER() if ch == "\n" else key(ch)
    return out


def send(handle, records):
    """All records in ONE call: that is what a paste looks like to the reader."""
    arr = (INPUT_RECORD * len(records))(*records)
    written = w.DWORD()
    if not k32.WriteConsoleInputW(handle, arr, len(records), ctypes.byref(written)):
        raise ctypes.WinError(ctypes.get_last_error())
    return written.value


def typed(handle, records, gap=0.06):
    """Key by key, as slowly as a person."""
    for i in range(0, len(records), 2):
        send(handle, records[i:i + 2])
        time.sleep(gap)


def results():
    try:
        with open(RESULTS, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]
    except FileNotFoundError:
        return []


def wait_for(n, limit=15.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if any(r.get("waiting") == n for r in results()):
            time.sleep(0.25)          # let the reader reach its loop
            return
        if any("crashed" in r for r in results()):
            raise RuntimeError("the child crashed")
        time.sleep(0.05)
    raise TimeoutError(f"the child never reached step {n}")


def screen_text():
    out = k32.CreateFileW("CONOUT$", GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)
    info = CSBI()
    if not k32.GetConsoleScreenBufferInfo(out, ctypes.byref(info)):
        return "(the screen buffer could not be read)"
    width, rows = info.dwSize.X, info.dwCursorPosition.Y + 1
    lines = []
    for y in range(rows):
        buf = ctypes.create_unicode_buffer(width + 1)
        got = w.DWORD()
        k32.ReadConsoleOutputCharacterW(out, buf, width, COORD(0, y), ctypes.byref(got))
        lines.append(buf.value[:got.value].rstrip())
    return "\n".join(lines)


def main():
    for path in (RESULTS, SCREEN, DRIVER_LOG):
        if os.path.exists(path):
            os.remove(path)
    signal.signal(signal.SIGINT, lambda *a: log("driver saw Ctrl+C (ignored)"))
    handle = conin()
    log(f"console input handle: {handle}")
    env = {k: v for k, v in os.environ.items() if k != "NO_COLOR"}     # as in the owner's own terminal
    child = subprocess.Popen([sys.executable, "-u", os.path.join(HERE, "child.py"), RESULTS], env=env)
    log(f"child pid {child.pid}")
    try:
        wait_for(1); typed(handle, text("hello") + ENTER())
        wait_for(2); send(handle, text("line1\nline2\nline3")); time.sleep(0.4); typed(handle, ENTER())
        wait_for(3); typed(handle, text("abc") + BACKSPACE() + text("d") + ENTER())
        wait_for(4); typed(handle, text("junk") + ESC() + text("kept") + ENTER())
        wait_for(5); typed(handle, UP() + text("x") + ENTER())
        wait_for(6); typed(handle, text("a\\") + ENTER() + text("b") + ENTER(), gap=0.12)
        wait_for(7); typed(handle, ENTER() + text("z") + ENTER(), gap=0.12)
        wait_for(8); typed(handle, key("\x1a", vk=0x5A, flags=LEFT_CTRL))
        wait_for(9)                                   # nothing typed: the child's own timer sets the abort flag
        wait_for(10); time.sleep(0.8); typed(handle, text("after") + ENTER())
        wait_for(11); time.sleep(0.4); typed(handle, text("qw") + ESC())
        wait_for(12); time.sleep(0.3); k32.GenerateConsoleCtrlEvent(0, 0); log("sent the Ctrl+C signal (12)")
        wait_for(13); time.sleep(0.3); typed(handle, key("\x03", vk=0x43, flags=LEFT_CTRL)); log("sent \\x03 (13)")
        wait_for(14); time.sleep(0.5); k32.GenerateConsoleCtrlEvent(0, 0); log("sent the Ctrl+C signal (14)")
        child.wait(timeout=15)
        log(f"child exit code {child.returncode}")
    except BaseException as exc:   # noqa: BLE001 - a probe: report, then clean up
        log(f"driver problem: {exc!r}")
    finally:
        if child.poll() is None:
            child.kill()
            log("child killed by the driver")
        with open(SCREEN, "w", encoding="utf-8") as fh:
            fh.write(screen_text())
        log("done")


if __name__ == "__main__":
    main()
