"""Reads messages with the REAL KeyConsole on a real (hidden) Windows console.

The driver next to this file puts key events into that console's input
buffer. Each step writes one JSON line to the results file, so the driver
knows when to send the next keys.
"""
import json
import sys
import threading
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
from paddock.console import KeyConsole, make_console   # noqa: E402

RESULTS = sys.argv[1]


def note(**fields):
    with open(RESULTS, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(fields) + "\n")


def main():
    con = make_console()
    note(console=type(con).__name__, color=getattr(con, "color", None), stdin_tty=sys.stdin.isatty(),
         stdout_tty=sys.stdout.isatty())
    assert isinstance(con, KeyConsole)
    never = threading.Event()

    for n in range(1, 9):                      # 1..8: plain reads
        note(waiting=n)
        try:
            got = con.read_message("you> ", never)
        except KeyboardInterrupt:
            got = "KeyboardInterrupt"
        note(n=n, got=got)

    # 9: the abort flag is set while nothing is typed
    abort = threading.Event()
    threading.Timer(0.5, abort.set).start()
    note(waiting=9)
    started = time.monotonic()
    got = con.read_message("you> ", abort)
    note(n=9, got=got, after_s=round(time.monotonic() - started, 2))

    # 10: the idle callback prints once, then a message is typed
    calls = []

    def idle(seconds):
        calls.append(seconds)
        if seconds > 0.3 and not any(c < 0 for c in calls):
            calls.append(-1.0)                 # marker: "printed"
            con.write("\n(idle note)\n", "note")
            return True
        return False

    note(waiting=10)
    got = con.read_message("you> ", never, idle)
    note(n=10, got=got, idle_calls=len(calls), longest=round(max(calls), 2), printed=calls.count(-1.0))

    # 11: Esc while "the model works"
    note(waiting=11)
    seen, deadline = False, time.monotonic() + 3.0
    looks = 0
    while time.monotonic() < deadline and not seen:
        seen = con.escape_pressed()
        looks += 1
        time.sleep(0.05)
    note(n=11, got=seen, looks=looks)

    # 12: Ctrl+C as a real console signal, while reading
    note(waiting=12)
    try:
        got = con.read_message("you> ", never)
    except KeyboardInterrupt:
        got = "KeyboardInterrupt"
    note(n=12, got=got)

    # 13: Ctrl+C as a character record in the input buffer, while reading
    note(waiting=13)
    try:
        got = con.read_message("you> ", never)
    except KeyboardInterrupt:
        got = "KeyboardInterrupt"
    note(n=13, got=got)

    # 14: Ctrl+C as a real console signal, while "the model works" (escape_pressed is polled in a thread)
    note(waiting=14)
    result = {"got": "nothing"}

    def poll():
        end = time.monotonic() + 3.0
        while time.monotonic() < end:
            try:
                if con.escape_pressed():
                    result["got"] = "escape"
                    return
            except KeyboardInterrupt:
                result["got"] = "KeyboardInterrupt in the key thread"
                return
            time.sleep(0.05)

    t = threading.Thread(target=poll, daemon=True)
    t.start()
    try:
        t.join(4.0)
        main_thread = "no exception"
    except KeyboardInterrupt:
        main_thread = "KeyboardInterrupt in the main thread"
    note(n=14, got=result["got"], main_thread=main_thread)
    note(done=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException as exc:   # noqa: BLE001 - this is a probe: report everything
        note(crashed=repr(exc))
        raise
