"""Second probe of the real KeyConsole: the cases review E raised (see driver2.py)."""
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
    note(console=type(con).__name__, color=getattr(con, "color", None))
    assert isinstance(con, KeyConsole)
    never = threading.Event()
    for n in range(1, 10):
        note(waiting=n)
        try:
            got = con.read_message("you> ", never)
        except KeyboardInterrupt:
            got = "KeyboardInterrupt"
        note(n=n, got=got)

    note(waiting=10)
    seen, looks, slowest = False, 0, 0.0
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and not seen:
        t = time.monotonic()
        seen = con.escape_pressed()
        slowest = max(slowest, time.monotonic() - t)
        looks += 1
        time.sleep(0.05)
    note(n=10, got=seen, looks=looks, slowest_look_ms=round(slowest * 1000, 1))
    note(done=True)


if __name__ == "__main__":
    try:
        main()
    except BaseException as exc:   # noqa: BLE001 - a probe: report everything
        note(crashed=repr(exc))
        raise
