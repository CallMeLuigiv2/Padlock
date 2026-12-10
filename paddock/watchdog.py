"""The host watchdog: a second pair of eyes that does not trust anything else.

The container limits should already make it impossible for the model to hurt the
PC. The watchdog assumes they might fail. It runs on the host in its own thread,
looks at the REAL machine every couple of seconds (four times a second while a
model is loading), and pulls the plug (sets the abort flag) when free RAM, free
virtual memory, free disk or GPU temperature leaves the safe range, when the GPU
lock is lost, or when you drop a file named STOP.

Two details that were both learned the hard way:

  * Memory is read by a system call that takes microseconds. The GPU is read by
    starting `nvidia-smi`, which can take seconds when the driver is busy, and
    it is busiest while a model loads. So the GPU is read by a second thread,
    and a slow GPU reading never delays a look at memory.
  * After the first alarm the watchdog goes on watching and recording until it
    is told to stop. The abort flag can only be raised once, but the run's
    tear-down (saving the changes) happens after it, and the record of what the
    PC did then belongs in the run's log.
"""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

from .config import GuardConfig
from .transcript import Transcript
from .winjob import NO_CTRL_C


def memory_mb() -> tuple[float, float]:
    """(free RAM, free commit) in MB.

    Free RAM is what Windows could hand out right now (free + cached-but-reclaimable).
    Free commit is how much more memory Windows can still PROMISE to programs
    before it reaches its limit (RAM + page file). A program that asks for
    memory past that limit is refused, whichever program it is. A big model
    load asks for about 22 GB at once, so this is the number that runs out
    first on this PC, long before free RAM does.
    """
    if sys.platform == "win32":
        class MemoryStatus(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        status = MemoryStatus()
        status.dwLength = ctypes.sizeof(MemoryStatus)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.ullAvailPhys / 1048576, status.ullAvailPageFile / 1048576
    with open("/proc/meminfo") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) / 1024, float("inf")
    return float("inf"), float("inf")


def free_ram_mb() -> float:
    return memory_mb()[0]


def gpu_sample() -> dict[str, float] | None:
    """VRAM used/total (MiB), temperature (C) and load (%) from nvidia-smi, or None."""
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total,temperature.gpu,utilization.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=10,
            creationflags=NO_CTRL_C).stdout       # a Ctrl+C must not blind the look at the GPU in the tear-down
        used, total, temp, util = (float(x) for x in out.strip().splitlines()[0].split(","))
        return {"vram_used_mb": used, "vram_total_mb": total, "gpu_temp_c": temp, "gpu_util": util}
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def quick_sample(disk_path: Path) -> dict[str, Any]:
    """Memory and disk only. Cheap enough to read several times a second."""
    ram, commit = memory_mb()
    sample: dict[str, Any] = {
        "free_ram_mb": round(ram),
        "free_disk_gb": round(shutil.disk_usage(disk_path).free / 1e9, 1),
    }
    if commit != float("inf"):
        sample["free_commit_mb"] = round(commit)
    return sample


def host_sample(disk_path: Path) -> dict[str, Any]:
    """Memory, disk and GPU. Starts `nvidia-smi`, so it can take seconds."""
    sample = quick_sample(disk_path)
    sample.update(gpu_sample() or {})
    return sample


def memory_shortfall(cfg: GuardConfig, sample: dict[str, Any]) -> str:
    """Why the model must not be loaded right now, or '' if there is room for it."""
    if sample["free_ram_mb"] < cfg.min_free_ram_to_start_mb:
        return (f"only {sample['free_ram_mb']} MB of RAM is free; loading the model needs "
                f"{cfg.min_free_ram_to_start_mb}")
    commit = sample.get("free_commit_mb")
    if commit is not None and commit < cfg.min_free_commit_to_start_mb:
        return (f"only {commit} MB of virtual memory is left before Windows' limit; loading the model needs "
                f"{cfg.min_free_commit_to_start_mb}. Close programs or enlarge the page file "
                "(docs/THREAT-MODEL.md, 'Memory')")
    return ""


def wait_for_memory(cfg: GuardConfig, disk_path: Path, limit_s: float = 45.0) -> str:
    """Give a model server that was just stopped time to hand its memory back.

    Returns '' as soon as there is room to load the model, or the reason there
    still is not when the time is up.
    """
    deadline = time.monotonic() + limit_s
    while True:
        why = memory_shortfall(cfg, host_sample(disk_path))
        if not why or time.monotonic() >= deadline:
            return why
        time.sleep(1.0)


MAX_BLIND_CHECKS = 5      # this many failed looks in a row and the run is stopped
GPU_POLL_S = 2.0          # how often the second thread asks nvidia-smi


class Watchdog(threading.Thread):
    def __init__(self, cfg: GuardConfig, abort: threading.Event, transcript: Transcript | None,
                 stop_files: list[Path], disk_path: Path,
                 lock_held: Callable[[], bool] | None = None, record_every: int = 5,
                 deadline: float | None = None):
        super().__init__(daemon=True, name="paddock-watchdog")
        self.cfg, self.abort, self.log = cfg, abort, transcript
        self.stop_files, self.disk_path, self.lock_held = stop_files, disk_path, lock_held
        self.record_every = record_every
        # A time.monotonic() value. The agent loop has its own clock, but it can
        # only look at it between steps; the watchdog can end a step that hangs.
        self.deadline = deadline
        self.poll_s = cfg.poll_s      # the runner looks more often while the model loads
        self.reason = ""              # why the abort flag was raised (the first alarm)
        self.later: list[str] = []    # other alarms seen after it, during the tear-down
        self.worst: dict[str, float] = {}
        self._quit = threading.Event()
        self._low_ram_streak = 0
        self._gpu: dict[str, float] = {}          # the newest GPU reading, {} if the last try failed
        self._gpu_misses = 0                      # failed GPU readings in a row
        self._gpu_thread = threading.Thread(target=self._read_gpu, daemon=True, name="paddock-watchdog-gpu")

    def _read_gpu(self) -> None:
        while not self._quit.is_set():
            reading = gpu_sample()
            if reading is not None and not 0 <= reading["vram_used_mb"] <= reading["vram_total_mb"]:
                reading = None            # a meter that says nonsense (lab notebook, E05) is a meter we cannot read
            if reading is None:
                self._gpu, self._gpu_misses = {}, self._gpu_misses + 1
            else:
                self._gpu, self._gpu_misses = reading, 0
            self._quit.wait(GPU_POLL_S)

    def check(self, s: dict[str, Any]) -> str:
        """Returns why the run must stop, or '' if everything is in range."""
        for path in self.stop_files:
            if path.exists():
                return f"STOP file found: {path}"
        if self.deadline is not None and time.monotonic() > self.deadline:
            return "the time limit for the run was reached"
        if self.lock_held is not None and not self.lock_held():
            return "the GPU lock was lost"
        # One low reading can be a blip (a big allocation being set up); two in a row is real.
        self._low_ram_streak = self._low_ram_streak + 1 if s["free_ram_mb"] < self.cfg.min_free_ram_mb else 0
        if self._low_ram_streak >= 2:
            return f"host RAM low: {s['free_ram_mb']} MB free (limit {self.cfg.min_free_ram_mb})"
        # No "two in a row" here: when commit runs out, the next program that
        # asks for memory is refused, and it may not be ours.
        commit = s.get("free_commit_mb")
        if commit is not None and commit < self.cfg.min_free_commit_mb:
            return (f"host virtual memory low: {commit} MB left before Windows refuses memory requests "
                    f"(limit {self.cfg.min_free_commit_mb})")
        if s["free_disk_gb"] < self.cfg.min_free_disk_gb:
            return f"host disk low: {s['free_disk_gb']} GB free (limit {self.cfg.min_free_disk_gb})"
        if s.get("gpu_temp_c", 0) > self.cfg.max_gpu_temp_c:
            return f"GPU too hot: {s['gpu_temp_c']} C (limit {self.cfg.max_gpu_temp_c})"
        # A guard that cannot see the GPU must say so, not carry on as if it were cool.
        if self.cfg.require_gpu_reading and self._gpu_misses >= MAX_BLIND_CHECKS:
            return (f"the watchdog could not read the GPU {self._gpu_misses} times in a row "
                    "(nvidia-smi gives nothing), so its temperature is not being watched")
        return ""

    def run(self) -> None:
        self._gpu_thread.start()
        n = blind = 0
        last_why = ""
        while not self._quit.is_set():
            sample: dict[str, Any] = {}
            try:
                sample = {**quick_sample(self.disk_path), **self._gpu}
                worst = dict(self.worst)
                worst["min_free_ram_mb"] = min(worst.get("min_free_ram_mb", 1e12), sample["free_ram_mb"])
                if "free_commit_mb" in sample:
                    worst["min_free_commit_mb"] = min(worst.get("min_free_commit_mb", 1e12),
                                                      sample["free_commit_mb"])
                for key in ("vram_used_mb", "gpu_temp_c"):
                    if key in sample:
                        worst["max_" + key] = max(worst.get("max_" + key, 0), sample[key])
                self.worst = worst        # swapped in whole: a reader never sees it half-changed
                why = self.check(sample)
                blind = 0
            except Exception as exc:  # noqa: BLE001
                # A guard that cannot see must not quietly stop guarding. A few
                # failed looks are tolerated; after that the run is stopped.
                blind += 1
                why = ""
                if blind >= MAX_BLIND_CHECKS:
                    why = f"the watchdog could not read the state of the PC ({type(exc).__name__}: {exc})"[:200]
            if self.log is not None and ((why and why != last_why) or n % self.record_every == 0):
                try:
                    self.log.event("guard_sample", **sample, **({"stop": why} if why else {}))
                except Exception:  # noqa: BLE001 - the log may be full or closed; the guard goes on
                    pass
            if why and not self.reason:
                self.reason = why
                self.abort.set()
            elif why and why != self.reason and why not in self.later and len(self.later) < 10:
                self.later.append(why)
            # No `return` after an alarm: the tear-down that follows is watched and recorded too.
            last_why = why
            n += 1
            # In short slices, so that a change of poll_s (the runner and the
            # benchmark shorten it while a model loads) takes effect at once.
            waited = 0.0
            while waited < self.poll_s and not self._quit.wait(min(0.25, self.poll_s)):
                waited += min(0.25, self.poll_s)

    def stop(self) -> None:
        """Stop looking, and wait until the thread has really ended."""
        self._quit.set()
        if self.is_alive() and threading.current_thread() is not self:
            self.join(timeout=15)
        if self._gpu_thread.is_alive():
            self._gpu_thread.join(timeout=15)     # nvidia-smi has a 10 s limit of its own
