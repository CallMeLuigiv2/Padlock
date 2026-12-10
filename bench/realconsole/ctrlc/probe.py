"""Ctrl+C during the work, and a second Ctrl+C during the clean-up, on a real console. No model.

What is real: the console, the two Ctrl+C events (`GenerateConsoleCtrlEvent`),
Python's signal handling, and the harness's own `run_task` from set-up to the
end of its tear-down. What is a stand-in: the GPU lock, the model server, the
model and the sandbox (the stand-ins of the unit tests, `tests/test_review.py`).
The stand-in for "save the changes" takes three seconds, so that the second
Ctrl+C lands inside it.

Start it in a console of its own that nobody can see:
    Start-Process python -ArgumentList '"bench\\realconsole\\ctrlc\\probe.py"' -WindowStyle Hidden -Wait
It writes probe.log (what the driver did and the verdict) and child-output.txt
(what the harness printed) next to itself.
"""
import ctypes
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
LOG = HERE / "probe.log"
OUT = HERE / "child-output.txt"


def log(text: str) -> None:
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')}  {text}\n")


def pause(seconds: float) -> None:
    """A wait that Ctrl+C can end (the unit-test stand-ins switch `time.sleep` off)."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        threading.Event().wait(0.05)


def child() -> int:
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "tests"))
    from _pytest.monkeypatch import MonkeyPatch

    from paddock import runner
    from paddock.config import Config
    from test_review import Lifecycle

    def working(messages: list) -> None:
        print("WORKING", flush=True)
        pause(30.0)                           # the model "writes" until Ctrl+C arrives
        raise AssertionError("no Ctrl+C arrived in 30 s")

    patch = MonkeyPatch()
    life = Lifecycle(patch, Path(tempfile.mkdtemp(prefix="padlock-ctrlc-")), [working])
    plain_export = runner.DockerSandbox.export_changes

    def slow_export(self, baseline, run_dir):   # type: ignore[no-untyped-def]
        pause(3.0)                            # the second Ctrl+C arrives in here
        print("EXPORT DONE", flush=True)
        return plain_export(self, baseline, run_dir)

    patch.setattr(runner.DockerSandbox, "export_changes", slow_export)
    patch.setattr("paddock.watchdog.gpu_sample", lambda: {     # no nvidia-smi for a stand-in GPU
        "vram_used_mb": 900.0, "vram_total_mb": 12282.0, "gpu_temp_c": 45.0, "gpu_util": 0.0})
    result, run_dir = runner.run_task(Config(), "task")
    summary = life.summary(run_dir)
    print("reason:", result.reason, flush=True)
    print("teardown problems:", summary["teardown_problems"], flush=True)
    print("steps of the stand-ins:", life.log, flush=True)
    print("Ctrl+C handler restored:", signal.getsignal(signal.SIGINT) is signal.default_int_handler, flush=True)
    print("CHILD DONE", flush=True)
    return 0


def shown() -> str:
    return OUT.read_text(encoding="utf-8", errors="replace") if OUT.exists() else ""


def wait_for(text: str, limit_s: float) -> bool:
    end = time.monotonic() + limit_s
    while time.monotonic() < end:
        if text in shown():
            return True
        time.sleep(0.05)
    return False


def driver() -> int:
    for path in (LOG, OUT):
        if path.exists():
            path.unlink()
    presses: list[float] = []
    signal.signal(signal.SIGINT, lambda *a: presses.append(time.monotonic()))    # the driver itself goes on
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    with open(OUT, "wb") as out:
        proc = subprocess.Popen([sys.executable, "-u", str(Path(__file__).resolve()), "child"],
                                stdout=out, stderr=subprocess.STDOUT, cwd=str(ROOT))
        log(f"child pid {proc.pid}")
        if not wait_for("WORKING", 60):
            log("FAIL: the child never reached the model call")
            proc.kill()
            return 1
        time.sleep(0.3)
        k32.GenerateConsoleCtrlEvent(0, 0)
        log("sent Ctrl+C number 1 (during the work)")
        if not wait_for("clean-up: save changes", 20):
            log("FAIL: no 'clean-up: save changes' line after the first Ctrl+C")
            proc.kill()
            return 1
        time.sleep(0.7)
        k32.GenerateConsoleCtrlEvent(0, 0)
        log("sent Ctrl+C number 2 (during 'save changes')")
        try:
            code = proc.wait(timeout=90)
        except subprocess.TimeoutExpired:
            log("FAIL: the child did not end within 90 s")
            proc.kill()
            return 1
    text = shown()
    checks = {
        "exit code 0": code == 0,
        "the first Ctrl+C is answered at once": "Ctrl+C: stopping. The changes are saved" in text,
        "the second Ctrl+C is answered": "Ctrl+C seen. The clean-up goes on" in text,
        "the step it landed in was finished": "EXPORT DONE" in text,
        "the run ended as a Ctrl+C": "reason: aborted: Ctrl+C" in text,
        "no clean-up problem": "teardown problems: []" in text,
        "the lock was released last": "'lock.release']" in text,
        "Ctrl+C works again afterwards": "Ctrl+C handler restored: True" in text,
        "no traceback": "Traceback" not in text,
    }
    for name, ok in checks.items():
        log(f"{'ok  ' if ok else 'FAIL'}  {name}")
    log(f"child exit code {code}; the driver itself saw {len(presses)} Ctrl+C")
    log("done: " + ("all as expected" if all(checks.values()) else "NOT as expected"))
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(child() if sys.argv[1:] == ["child"] else driver())
