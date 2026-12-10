"""E10: what is left behind when the harness is killed with no warning?

    python bench/hardkill.py              (loads the model: uses the GPU for about a minute)
    python bench/hardkill.py --box-only   (no model, no GPU: tests only the sandbox container)

A `finally:` block runs on an error and on Ctrl+C. It does not run when the
process is ended from outside (Task Manager, a crash of the terminal, a power
cut of the session). So "the tear-down code is correct" proves nothing about
that case. This script tests it for real:

  1. start a real run, wait until its loop is running and then 10 seconds more,
  2. end the harness process with TerminateProcess (no clean-up code of ours runs),
  3. watch the four things the run was holding until each is gone, and time it:
       the sandbox container, the private model server, the model's GPU memory,
       the GPU lock.

It also checks that your own Ollama (the one in the system tray) was not touched.

Exit code 0 if everything was gone within the time limit, 1 if something was
left (it is listed, and nothing is cleaned up by this script).

`--box-only` starts only a sandbox container from a small helper process and
kills that process two ways: with TerminateProcess (the container must go by
itself within a minute) and together with all its child processes (then the
helper that removes the container dies too, and the container is expected to
STAY until its own lifetime ends or the next run clears it; this script
removes it afterwards, because it started it).
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paddock.backend import BackendError, OllamaBackend    # noqa: E402
from paddock.config import config_path_from, load_config   # noqa: E402
from paddock.gpulock import GpuBusy, GpuLock, GpuLockError # noqa: E402
from paddock.sandbox import SandboxError, leftover_containers  # noqa: E402
from paddock.server import PRIVATE_PORT                    # noqa: E402
from paddock.watchdog import host_sample                   # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TASK = ("Write a detailed essay of at least 3,000 words about the history of operating systems "
        "to /work/essay.md with the write_file tool, in one call. Then call finish.")
WAIT_BEFORE_KILL_S = 10.0
LIMIT_S = 90.0


def port_open() -> bool:
    try:
        with socket.create_connection(("127.0.0.1", PRIVATE_PORT), timeout=1.0):
            return True
    except OSError:
        return False


def lock_free(cfg) -> bool:
    if not cfg.guard.use_gpu_lock:
        return True            # the run takes no lock, so there is none to be left behind
    lock = GpuLock(cfg.guard)
    try:
        lock.acquire()
    except (GpuBusy, GpuLockError):
        return False           # held, or WSL gave no answer: either way not SEEN to be free
    lock.release()
    return True


def boxes() -> list[str] | None:
    """Names of run containers, or None if Docker could not say (which is not the same as none)."""
    try:
        return leftover_containers()
    except SandboxError:
        return None


def wait_for_line(proc: subprocess.Popen, start: str, limit_s: float) -> bool:
    """Echo the child's output until a line that begins with `start`. False if it ends or time runs out first."""
    seen = threading.Event()

    def watch() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            print("   child:", line.rstrip())
            if line.startswith(start):
                seen.set()

    threading.Thread(target=watch, daemon=True).start()
    deadline = time.monotonic() + limit_s
    while not seen.wait(0.5):
        if proc.poll() is not None or time.monotonic() > deadline:
            return seen.is_set()
    return True


# Runs in a process of its own: starts one sandbox container the way a run does, then idles.
BOX_CHILD = (
    "import sys, time\n"
    "sys.path.insert(0, sys.argv[1])\n"
    "from paddock.config import load_config\n"
    "from paddock.sandbox import DockerSandbox\n"
    "box = DockerSandbox(load_config().sandbox, sys.argv[2], lifetime_s=600)\n"
    "box.start()\n"
    "print('started', flush=True)\n"
    "time.sleep(600)\n")


def box_only() -> int:
    """Kill a process that owns a sandbox container, and see whether the container goes away."""
    if boxes():
        print("a container from an earlier run is still here; not starting:", boxes())
        return 1
    outcome: dict[str, dict] = {}
    for how in ("terminate", "kill-with-children"):
        name = f"paddock-hardkill-{how}-{time.strftime('%H%M%S')}"
        proc = subprocess.Popen([sys.executable, "-u", "-c", BOX_CHILD, str(ROOT), name], cwd=ROOT,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if not wait_for_line(proc, "started", 180.0):
            proc.kill()
            print(f"{how}: the container was never started; nothing was tested")
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
            return 1
        there = name in (boxes() or [])
        if how == "terminate":
            proc.kill()                           # TerminateProcess on the owner only
        else:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, timeout=30)
        killed = time.monotonic()
        gone_after: float | None = None
        limit = 60.0 if how == "terminate" else 20.0
        while time.monotonic() - killed < limit:
            now = boxes()
            if now is not None and name not in now:
                gone_after = round(time.monotonic() - killed, 1)
                break
            time.sleep(0.5)
        outcome[how] = {"container": name, "was_running_before_the_kill": there, "gone_after_s": gone_after,
                        "watched_for_s": limit}
        print(f"{how}: container {'gone after %.1f s' % gone_after if gone_after is not None else 'STILL THERE after %d s' % limit}")
        if gone_after is None:                    # this script started it, so this script removes it
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=60)
            now = boxes()
            outcome[how]["removed_by_this_script"] = now is not None and name not in now
    out = ROOT / "bench" / "results" / f"e10b-hardkill-box-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(outcome, indent=2), encoding="utf-8")
    print("raw data:", out)
    # The pass condition is the first case only. The second is recorded as a known limit.
    first = outcome["terminate"]
    return 0 if first["was_running_before_the_kill"] and first["gone_after_s"] is not None else 1


def tray_models(cfg) -> list[str] | None:
    try:
        return [str(m.get("name")) for m in OllamaBackend(cfg.model).loaded()]
    except BackendError:
        return None            # your Ollama is not running: nothing to compare


def main() -> int:
    if "--box-only" in sys.argv[1:]:
        return box_only()
    config_path = config_path_from(sys.argv[1:])
    cfg = load_config(config_path)
    before = {"vram_used_mb": host_sample(ROOT).get("vram_used_mb"), "boxes": boxes(),
              "private_server": port_open(), "tray_models": tray_models(cfg)}
    print("before:", before)
    if before["boxes"] is None or before["vram_used_mb"] is None:
        print("Docker or nvidia-smi gave no answer, so nothing could be compared afterwards; not starting")
        return 1
    if before["boxes"] or before["private_server"]:
        print("something from an earlier run is still here; not starting")
        return 1

    # -u: without it the child's "running." line would sit in a buffer until the child ends.
    settings = ["--config", str(config_path)] if config_path else []     # the run must use the same settings
    proc = subprocess.Popen([sys.executable, "-u", "-m", "paddock", *settings, "run", "--label", "hardkill",
                             "--task", TASK], cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if not wait_for_line(proc, "running.", 300.0):
        if proc.poll() is None:
            proc.kill()
            print("the run was still in set-up after 300 s and has been killed. Run `python -m paddock doctor` "
                  "to see whether anything was left behind.")
        print("the run never got as far as the loop (it was refused, or it failed during set-up); nothing was tested")
        return 1
    time.sleep(WAIT_BEFORE_KILL_S)
    during = {"vram_used_mb": host_sample(ROOT).get("vram_used_mb"), "boxes": boxes(),
              "private_server": port_open(), "lock_free": lock_free(cfg), "harness_alive": proc.poll() is None}
    print("while running:", during)
    if not during["harness_alive"]:
        print("the run ended by itself before the kill; nothing was tested")
        return 1

    proc.kill()                                  # TerminateProcess: the harness gets no chance to clean up
    killed = time.monotonic()
    baseline = before["vram_used_mb"]
    gone: dict[str, float | None] = {"sandbox container": None, "private model server": None,
                                     "model's GPU memory": None, "GPU lock": None}
    def since_kill() -> float:
        # Taken AFTER each look, not once per pass: a look at Docker or at the
        # lock takes up to a second, and the first run of this script (E10,
        # 2026-12-10) stamped every look of a pass with the time the pass began.
        return round(time.monotonic() - killed, 1)

    while time.monotonic() - killed < LIMIT_S and any(v is None for v in gone.values()):
        if gone["sandbox container"] is None and boxes() == []:      # None = Docker could not say
            gone["sandbox container"] = since_kill()
        if gone["private model server"] is None and not port_open():
            gone["private model server"] = since_kill()
        used = host_sample(ROOT).get("vram_used_mb")
        if gone["model's GPU memory"] is None and used is not None and used <= baseline + 500:
            gone["model's GPU memory"] = since_kill()                  # only a reading counts as "seen to be gone"
        if gone["GPU lock"] is None and lock_free(cfg):
            gone["GPU lock"] = since_kill()
        time.sleep(0.5)

    after = {"vram_used_mb": host_sample(ROOT).get("vram_used_mb"), "boxes": boxes(),
             "private_server": port_open(), "tray_models": tray_models(cfg)}
    print("\nafter the harness was killed (seconds until each thing was seen to be gone):")
    for name, seconds in gone.items():
        print(f"   {name:<22} {'gone after %5.1f s' % seconds if seconds is not None else 'STILL THERE after %d s' % LIMIT_S}")
    untouched = before["tray_models"] == after["tray_models"]
    print(f"   {'your own Ollama':<22} {'untouched' if untouched else 'CHANGED'}: "
          f"{before['tray_models']} -> {after['tray_models']}")
    out = ROOT / "bench" / "results" / f"e10-hardkill-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"before": before, "during": during, "gone_after_s": gone, "after": after,
                               "wait_before_kill_s": WAIT_BEFORE_KILL_S, "limit_s": LIMIT_S}, indent=2),
                   encoding="utf-8")
    print("raw data:", out)
    return 0 if all(v is not None for v in gone.values()) and untouched else 1


if __name__ == "__main__":
    raise SystemExit(main())
