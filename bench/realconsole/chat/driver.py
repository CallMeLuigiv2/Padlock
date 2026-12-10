"""A whole chat session with the real model, typed into a real (hidden) console.

Started with a hidden console of its own. It runs `python -m paddock chat`
in that console and puts key events into the console's input buffer, the way
a keyboard would. Nothing is sent to the desktop and nothing on the screen
is captured: what is read back is this hidden console's own text.

    python driver.py session     a full session: typed message, /status, pasted message, idle unload and
                                 reload, Esc in the middle of a turn, a follow-up, /diff, /exit
    python driver.py ctrlc       a session ended by Ctrl+C in the middle of a turn
"""
import ctypes
import ctypes.wintypes as w
import glob
import json
import os
import signal
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = str(__import__("pathlib").Path(__file__).resolve().parents[3])
MODE = sys.argv[1] if len(sys.argv) > 1 else "session"
LABEL = "chat-e2e" if MODE == "session" else "chat-ctrlc"
OUT = os.path.join(HERE, MODE)
LOG = os.path.join(OUT, "driver.log")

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
k32.SetConsoleScreenBufferSize.argtypes = [w.HANDLE, COORD]

GENERIC_RW, SHARE_RW, OPEN_EXISTING = 0x80000000 | 0x40000000, 0x1 | 0x2, 3
T0 = time.monotonic()


def log(text):
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')} +{time.monotonic() - T0:6.1f}s  {text}\n")


def key(char="", vk=0, scan=0, flags=0):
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


def text(chars):
    out = []
    for ch in chars:
        out += key("\r", vk=0x0D) if ch == "\n" else key(ch)
    return out


class Keyboard:
    def __init__(self):
        self.handle = k32.CreateFileW("CONIN$", GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)

    def send(self, records):
        arr = (INPUT_RECORD * len(records))(*records)
        written = w.DWORD()
        if not k32.WriteConsoleInputW(self.handle, arr, len(records), ctypes.byref(written)):
            raise ctypes.WinError(ctypes.get_last_error())

    def type(self, chars, gap=0.02):
        """Key by key, then Enter."""
        records = text(chars)
        for i in range(0, len(records), 2):
            self.send(records[i:i + 2])
            time.sleep(gap)
        time.sleep(0.15)
        self.send(key("\r", vk=0x0D))

    def paste(self, chars):
        """Everything in one call, as a paste arrives. Then Enter, typed."""
        self.send(text(chars))
        time.sleep(0.5)
        self.send(key("\r", vk=0x0D))

    def escape(self):
        self.send(key("\x1b", vk=0x1B))


class Screen:
    def __init__(self):
        self.handle = k32.CreateFileW("CONOUT$", GENERIC_RW, SHARE_RW, None, OPEN_EXISTING, 0, None)
        info = CSBI()
        k32.GetConsoleScreenBufferInfo(self.handle, ctypes.byref(info))
        log(f"console buffer {info.dwSize.X} x {info.dwSize.Y}")
        if info.dwSize.Y < 3000:
            ok = k32.SetConsoleScreenBufferSize(self.handle, COORD(max(info.dwSize.X, 120), 9000))
            log(f"asked for a 9000-line buffer: {bool(ok)}")

    def lines(self):
        info = CSBI()
        if not k32.GetConsoleScreenBufferInfo(self.handle, ctypes.byref(info)):
            return []
        width, rows = info.dwSize.X, info.dwCursorPosition.Y + 1
        out = []
        for y in range(rows):
            buf = ctypes.create_unicode_buffer(width + 1)
            got = w.DWORD()
            k32.ReadConsoleOutputCharacterW(self.handle, buf, width, COORD(0, y), ctypes.byref(got))
            out.append(buf.value[:got.value].rstrip())
        return out

    def text(self):
        return "\n".join(self.lines())

    def at_prompt(self):
        lines = [line for line in self.lines() if line.strip()]
        return bool(lines) and lines[-1].strip() == "you>"

    def save(self, name):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
            fh.write(self.text())


def wait(what, check, limit, child):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        if check():
            log(f"ok: {what}")
            return True
        if child.poll() is not None:
            log(f"the chat ended (exit code {child.returncode}) while waiting for: {what}")
            return False
        time.sleep(0.25)
    log(f"TIMED OUT after {limit}s waiting for: {what}")
    return False


def gpu_used():
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=20).stdout.strip()
        return int(out.splitlines()[0])
    except Exception as exc:   # noqa: BLE001
        return f"unreadable ({exc})"


class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [("dwLength", w.DWORD), ("dwMemoryLoad", w.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]


def lock_free_for_others():
    """Asked the way the other agent would ask: can the GPU lock be taken right now? (Takes it for an instant.)"""
    try:
        done = subprocess.run(["wsl.exe", "-d", "Ubuntu", "-e", "flock", "-n", "/tmp/gpu.lock", "true"],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                              creationflags=subprocess.CREATE_NO_WINDOW)      # out of reach of this console's Ctrl+C
        return done.returncode == 0
    except Exception as exc:   # noqa: BLE001
        return f"unreadable ({exc})"


def memory():
    """(free RAM, room before Windows' commit limit), in MB."""
    m = MEMORYSTATUSEX()
    m.dwLength = ctypes.sizeof(m)
    k32.GlobalMemoryStatusEx(ctypes.byref(m))
    return f"free RAM {m.ullAvailPhys // 2**20} MB, commit room {m.ullAvailPageFile // 2**20} MB"


def run_dir():
    found = sorted(glob.glob(os.path.join(PROJECT, "runs", f"*-{LABEL}")))
    return found[-1] if found else None


def events(kind=None):
    folder = run_dir()
    if not folder:
        return []
    try:
        with open(os.path.join(folder, "transcript.jsonl"), encoding="utf-8") as fh:
            rows = [json.loads(line) for line in fh if line.strip()]
    except (OSError, ValueError):
        return []
    return [r for r in rows if kind is None or r.get("kind") == kind]


def replies():
    return len(events("reply"))


def start_chat(extra):
    env = {k: v for k, v in os.environ.items() if k != "NO_COLOR"}       # as in the owner's own terminal
    env["PYTHONUNBUFFERED"] = "1"
    args = [sys.executable, "-m", "paddock", "chat", "--label", LABEL] + extra
    log("starting: " + " ".join(args[1:]))
    return subprocess.Popen(args, cwd=PROJECT, env=env)


def session():
    kb, screen = Keyboard(), Screen()
    log(f"GPU memory in use before: {gpu_used()} MiB")
    child = start_chat(["--think", "low", "--idle-minutes", "0.5"])
    ok = wait("the first prompt (set-up and model load)", screen.at_prompt, 300, child)
    screen.save("0-ready.txt")
    if not ok:
        return child

    kb.type("Create /work/hello.py that prints the sum of the numbers 1 to 100. Run it and tell me what it printed.")
    wait("answer 1", lambda: replies() >= 1 and screen.at_prompt(), 240, child)
    screen.save("1-first-answer.txt")

    kb.type("/status")
    time.sleep(0.5)
    wait("the prompt after /status", screen.at_prompt, 20, child)

    kb.paste("Now change hello.py so that it:\n- prints the sum of 1 to 10\n- and on a second line the word done\n"
             "Run it again and show me the output.")
    wait("answer 2 (the pasted message)", lambda: replies() >= 2 and screen.at_prompt(), 240, child)
    screen.save("2-pasted-message.txt")
    log(f"GPU memory in use, model loaded: {gpu_used()} MiB; {memory()}; "
        f"GPU lock free for others: {lock_free_for_others()}")

    wait("the idle unload (no key for 30 s)", lambda: len(events("idle_unload")) >= 1, 150, child)
    time.sleep(3)
    log(f"after the idle unload: GPU memory in use {gpu_used()} MiB; GPU lock free for others: "
        f"{lock_free_for_others()}; the event: {events('idle_unload')[-1:]}")
    screen.save("3-after-idle-unload.txt")

    kb.type("What does /work/hello.py print now? Run it once more and tell me.")
    wait("answer 3 (after the model was loaded again)", lambda: replies() >= 3 and screen.at_prompt(), 300, child)
    screen.save("4-after-reload.txt")
    log(f"after the reload: GPU memory in use {gpu_used()} MiB; GPU lock free for others: {lock_free_for_others()}")

    kb.type("Write a story of about 800 words about a lighthouse keeper into /work/story.txt, "
            "then read the whole file back to me.")
    seen = len(events("turn"))
    time.sleep(6.0)                                   # let it get into the turn
    log(f"pressing Esc (model turns finished since the message: {len(events('turn')) - seen})")
    pressed = time.monotonic()
    kb.escape()
    if wait("the prompt back after Esc", lambda: replies() >= 4 and screen.at_prompt(), 60, child):
        log(f"Esc to prompt: {time.monotonic() - pressed:.1f} s")
    screen.save("5-after-esc.txt")

    kb.type("What was the last thing I asked you for, and did you finish it? Answer in two sentences.")
    wait("answer 5 (after the interrupted turn)", lambda: replies() >= 5 and screen.at_prompt(), 240, child)
    screen.save("6-after-follow-up.txt")

    kb.type("/diff")
    time.sleep(1.0)
    wait("the prompt after /diff", screen.at_prompt, 120, child)
    screen.save("7-after-diff.txt")

    # /clear makes the next prompt NOT continue the previous one. That is the case in which the
    # model server copies its old state into its prompt cache in system RAM (notebook, E11).
    log(f"before /clear: {memory()}")
    kb.type("/clear")
    time.sleep(0.5)
    wait("the prompt after /clear", screen.at_prompt, 20, child)
    kb.type("Which files are in /work now? List them with their sizes.")
    wait("answer 6 (new conversation, same box)", lambda: replies() >= 6 and screen.at_prompt(), 240, child)
    log(f"after the first answer of the new conversation: {memory()}")
    screen.save("8-after-clear.txt")

    kb.type("/exit")
    return child


def ctrlc():
    kb, screen = Keyboard(), Screen()
    log(f"GPU memory in use before: {gpu_used()} MiB")
    child = start_chat(["--think", "low"])
    if not wait("the first prompt (set-up and model load)", screen.at_prompt, 300, child):
        return child
    kb.type("Write a story of about 800 words about a lighthouse keeper into /work/story.txt, "
            "then read the whole file back to me.")
    time.sleep(6.0)
    log(f"before Ctrl+C: GPU memory in use {gpu_used()} MiB; GPU lock free for others: {lock_free_for_others()}")
    log("sending Ctrl+C to this console (everything that shares it gets the signal)")
    sent = time.monotonic()
    k32.GenerateConsoleCtrlEvent(0, 0)
    # The order that matters: the lock must not be free while the model is still on the GPU.
    while child.poll() is None and time.monotonic() - sent < 90:
        log(f"  +{time.monotonic() - sent:4.1f}s after Ctrl+C: GPU memory in use {gpu_used()} MiB; "
            f"GPU lock free for others: {lock_free_for_others()}")
        time.sleep(0.2)
    return child


def main():
    os.makedirs(OUT, exist_ok=True)
    for name in os.listdir(OUT):
        os.remove(os.path.join(OUT, name))
    signal.signal(signal.SIGINT, lambda *a: log("driver saw Ctrl+C (ignored)"))
    child = None
    try:
        child = session() if MODE == "session" else ctrlc()
        try:
            child.wait(timeout=180)
            log(f"chat exit code: {child.returncode}")
        except subprocess.TimeoutExpired:
            log("the chat did not end within 180 s of being asked to")
    except BaseException as exc:   # noqa: BLE001 - a probe: report, then clean up
        log(f"driver problem: {exc!r}")
    finally:
        try:
            Screen().save("9-final.txt")
        except Exception as exc:   # noqa: BLE001
            log(f"the final screen could not be saved: {exc!r}")
        if child is not None and child.poll() is None:
            # Do not kill it: a kill skips the tear-down. Ask the harness to stop the way a person would.
            folder = run_dir()
            if folder is None:
                child.kill()                      # no run folder: nothing was set up yet
                log("the chat had not created a run folder; ended it")
            else:
                stop = os.path.join(folder, "STOP")      # the run's own STOP file, never the project's
                open(stop, "w").close()
                log(f"asked the chat to stop with {stop}")
                try:
                    child.wait(timeout=180)
                    log(f"chat exit code after STOP: {child.returncode}")
                except subprocess.TimeoutExpired:
                    log("STILL RUNNING after STOP: needs a look")
        time.sleep(3)
        log(f"GPU memory in use after: {gpu_used()} MiB")
        log(f"run folder: {run_dir()}")
        log("driver done")


if __name__ == "__main__":
    main()
