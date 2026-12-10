"""What does Ctrl+C on the console do to the GPU lock helper?  No model, no GPU, no server.

Runs in a hidden console of its own. It takes a lock on a TEST file (not /tmp/gpu.lock, which
the eval run holds), sends Ctrl+C to its own console and looks whether the helper survived.
One arm per way of starting the helper.
"""
import ctypes
import dataclasses
import os
import subprocess
import sys
import time
import types

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[3]))
from paddock import gpulock                      # noqa: E402
from paddock.config import Config                # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(HERE, "probe.log")
LOCKFILE = "/tmp/paddock-ctrlc-probe.lock"
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
REAL_POPEN = subprocess.Popen
NEW_GROUP, NO_WINDOW = subprocess.CREATE_NEW_PROCESS_GROUP, subprocess.CREATE_NO_WINDOW


def log(text):
    with open(LOG, "a", encoding="utf-8") as fh:
        fh.write(f"{time.strftime('%H:%M:%S')}  {text}\n")


def quiet_sleep(seconds):
    """Sleep the whole time, and say whether Ctrl+C arrived in this (the main) thread."""
    end, seen = time.monotonic() + seconds, False
    while time.monotonic() < end:
        try:
            time.sleep(0.05)
        except KeyboardInterrupt:
            seen = True
    return seen


def free_for_others(cfg):
    """Asked from a separate process, the way the other agent would: can the lock be taken right now?"""
    done = REAL_POPEN(["wsl.exe", "-d", cfg.gpu_lock_distro, "-e", "flock", "-n", LOCKFILE, "true"],
                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                      creationflags=NO_WINDOW)
    return done.wait(timeout=60) == 0


def arm(name, flags, cfg):
    def popen(*args, **kwargs):
        if flags:
            kwargs["creationflags"] = flags
        return REAL_POPEN(*args, **kwargs)

    gpulock.subprocess = types.SimpleNamespace(Popen=popen, PIPE=subprocess.PIPE,
                                               TimeoutExpired=subprocess.TimeoutExpired)
    lock = gpulock.GpuLock(cfg)
    try:
        lock.acquire()
        log(f"[{name}] taken: held()={lock.held()}  free for others={free_for_others(cfg)}")
        k32.GenerateConsoleCtrlEvent(0, 0)
        seen = quiet_sleep(3.0)
        log(f"[{name}] 3 s after Ctrl+C: this process saw it={seen}  held()={lock.held()}  "
            f"free for others={free_for_others(cfg)}")
    except BaseException as exc:   # noqa: BLE001 - a probe: report it
        log(f"[{name}] problem: {exc!r}")
    finally:
        began = time.monotonic()
        lock.release()
        log(f"[{name}] release() took {time.monotonic() - began:.2f} s; free for others={free_for_others(cfg)}")


def main():
    if os.path.exists(LOG):
        os.remove(LOG)
    cfg = dataclasses.replace(Config().guard, gpu_lock_path=LOCKFILE, gpu_lock_wait_s=0)
    log(f"test lock file {LOCKFILE} in distro {cfg.gpu_lock_distro}")
    for name, flags in (("as it is now", 0), ("new process group", NEW_GROUP), ("no window", NO_WINDOW),
                        ("new group + no window", NEW_GROUP | NO_WINDOW), ("as it is now, again", 0)):
        arm(name, flags, cfg)
    log("done")


if __name__ == "__main__":
    main()
