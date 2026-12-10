"""Take turns on the GPU.

This PC's one GPU is shared with another agent that works inside WSL and wraps
its GPU jobs as `flock /tmp/gpu.lock <command>`. Our model server (Ollama) is a
Windows program and knows nothing about that file, so the harness takes the same
lock on its behalf: a tiny helper process inside WSL holds the lock for exactly
as long as the harness keeps a pipe to it open.

Order matters at the end of a run: unload the model FIRST, then release the
lock. Releasing first would tell the other agent "the GPU is yours" while 11 GB
of our model is still sitting on it.
"""
from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path

from .config import GuardConfig
from .winjob import OWN_CONSOLE, end_job, tie_to_parent


class GpuBusy(RuntimeError):
    """Someone else holds the GPU lock."""


class GpuLockError(RuntimeError):
    """The lock could not be asked for at all (WSL not answering, lock file not writable)."""


def to_wsl_path(path: Path) -> str:
    """C:\\Users\\me\\x  ->  /mnt/c/Users/me/x"""
    p = path.resolve()
    drive = p.drive.rstrip(":").lower()
    if not drive:
        raise ValueError(f"cannot map {p} into WSL")
    return f"/mnt/{drive}/" + "/".join(p.parts[1:])


class GpuLock:
    def __init__(self, cfg: GuardConfig):
        self.cfg = cfg
        self._proc: subprocess.Popen[bytes] | None = None
        self._job: object | None = None
        self._locked = False

    def acquire(self) -> None:
        script = to_wsl_path(Path(__file__).parent / "scripts" / "hold_lock.sh")
        # `-e` runs the program directly: no shell reads our arguments.
        args = ["wsl.exe", "-d", self.cfg.gpu_lock_distro, "-e", "bash", script,
                self.cfg.gpu_lock_path, str(self.cfg.gpu_lock_wait_s)]
        # OWN_CONSOLE: Ctrl+C in our console must not reach the helper. It did,
        # and the lock was free again while the model was still on the GPU.
        proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=OWN_CONSOLE)
        # Remembered at once: from here on release() can stop the helper, even
        # if Ctrl+C arrives while we are still waiting for its answer.
        self._proc = proc
        try:
            self._job = tie_to_parent(proc)     # dies with the harness even on a hard kill
        except OSError:
            self._job = None                    # the closing pipe still ends it
        answer: list[bytes] = []
        stdout = proc.stdout
        assert stdout is not None
        reader = threading.Thread(target=lambda: answer.append(stdout.readline()), daemon=True)
        wait = self.cfg.gpu_lock_wait_s
        ends = None if wait < 0 else time.monotonic() + wait + 60
        try:
            reader.start()
            # In short slices, not one long join: on Windows a join without a
            # time limit is not woken by Ctrl+C, and with gpu_lock_wait_s = -1
            # the wait lasts as long as the other job holds the lock.
            while reader.is_alive() and (ends is None or time.monotonic() < ends):
                reader.join(0.2)
        except BaseException:
            self.release()
            raise
        line = (answer[0] if answer else b"").decode("utf-8", "replace").strip()
        if line == "LOCKED":
            self._locked = True
            return
        silent = not line and reader.is_alive()
        proc.kill()
        err = proc.stderr.read().decode("utf-8", "replace")[:300] if proc.stderr else ""
        self.release()
        if line == "BUSY":
            raise GpuBusy("the GPU lock is held by another job; try later or set guard.gpu_lock_wait_s")
        if silent:
            raise GpuLockError(f"WSL gave no answer within {wait + 60} s (is the "
                               f"{self.cfg.gpu_lock_distro!r} distro installed and able to start?)")
        raise GpuLockError(f"could not take the GPU lock: {line or err or 'no answer from WSL'}")

    def held(self) -> bool:
        proc = self._proc          # read once: release() on another thread may clear it
        return self._locked and proc is not None and proc.poll() is None

    def release(self) -> None:
        proc, self._proc = self._proc, None
        job, self._job = self._job, None
        self._locked = False
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()      # `cat` in the helper sees end-of-input and exits
            proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
        finally:
            end_job(job)

    def __enter__(self) -> "GpuLock":
        self.acquire()
        return self

    def __exit__(self, *exc: object) -> None:
        self.release()
