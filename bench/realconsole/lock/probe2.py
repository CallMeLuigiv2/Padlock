"""The GPU lock helper as the harness now starts it: Ctrl+C, Ctrl+Break, and a hard kill of the harness.

No model, no GPU, no server. Runs in a hidden console of its own, on a TEST lock file.
    python probe2.py            the three checks
    python probe2.py holder     (used by the hard-kill check) take the lock, say so, sleep
"""
import ctypes
import dataclasses
import os
import signal
import subprocess
import sys
import time

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
from paddock import gpulock                      # noqa: E402
from paddock.config import Config                # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "probe2.log")
LOCKFILE = "/tmp/paddock-ctrlc-probe.lock"
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
CFG = dataclasses.replace(Config().guard, gpu_lock_path=LOCKFILE, gpu_lock_wait_s=0)


def log(text):
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')}  {text}\n")


def quiet_sleep(seconds):
    end, seen = time.monotonic() + seconds, False
    while time.monotonic() < end:
        try:
            time.sleep(0.05)
        except KeyboardInterrupt:
            seen = True
    return seen


def free_for_others():
    done = subprocess.Popen(["wsl.exe", "-d", CFG.gpu_lock_distro, "-e", "flock", "-n", LOCKFILE, "true"],
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    return done.wait(timeout=60) == 0


def signal_arm(name, event):
    lock = gpulock.GpuLock(CFG)
    try:
        lock.acquire()
        log(f"[{name}] taken: held()={lock.held()}  free for others={free_for_others()}")
        k32.GenerateConsoleCtrlEvent(event, 0)
        seen = quiet_sleep(3.0)
        log(f"[{name}] 3 s after it: this process saw Ctrl+C={seen}, Ctrl+Break={BREAKS[:]}  held()={lock.held()}  "
            f"free for others={free_for_others()}")
    except BaseException as exc:   # noqa: BLE001
        log(f"[{name}] problem: {exc!r}")
    finally:
        began = time.monotonic()
        lock.release()
        log(f"[{name}] release() took {time.monotonic() - began:.2f} s; free for others={free_for_others()}")


def hard_kill():
    """The harness dies with no clean-up at all. The helper has a console of its own now: does it still go?"""
    child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "holder"], stdout=subprocess.PIPE)
    line = child.stdout.readline().decode().strip()
    log(f"[hard kill] the holder says {line!r}; free for others={free_for_others()}")
    child.kill()                                   # TerminateProcess: no `finally`, no release()
    child.wait()
    began = time.monotonic()
    while time.monotonic() - began < 15:
        if free_for_others():
            break
        time.sleep(0.3)
    log(f"[hard kill] free for others {time.monotonic() - began:.1f} s after the kill: {free_for_others()}")
    left = subprocess.run(["wsl.exe", "-d", CFG.gpu_lock_distro, "-e", "pgrep", "-f", "hold_lock.sh"],
                          capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    log(f"[hard kill] hold_lock.sh processes still alive inside WSL: {left.stdout.split()}")


BREAKS = []

if __name__ == "__main__":
    if sys.argv[1:] == ["holder"]:
        lock = gpulock.GpuLock(CFG)
        lock.acquire()
        print("LOCKED", flush=True)
        time.sleep(120)
    else:
        if os.path.exists(LOG):
            os.remove(LOG)
        signal.signal(signal.SIGBREAK, lambda *a: BREAKS.append(1))     # the default would end this probe
        log(f"test lock file {LOCKFILE}; the helper's creation flags are the harness's own (gpulock.py)")
        signal_arm("Ctrl+C", 0)
        signal_arm("Ctrl+Break", 1)
        hard_kill()
        log("done")
