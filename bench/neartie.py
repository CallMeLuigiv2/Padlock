"""E02c: does drafting only speed the model up, or does it also change what the model prefers?

    python bench/neartie.py            (takes the GPU lock, uses a private server, about 3 minutes)
    python bench/neartie.py --config configs/no-lock.toml      (the same without the GPU lock)

E02b showed that the text written at temperature 0 depends on the draft depth,
and that the texts part ways after only a few words. Two explanations:

  A. Rounding. Checking several guessed tokens in one pass does the same
     arithmetic in a different order, which changes the last digits. If the two
     best candidate tokens are almost tied at some position, the last digits
     decide, and from there the texts differ. Harmless: either token was a
     reasonable pick.
  B. Drafting changes what the model prefers. Not harmless by default.

This script asks the server for the probabilities of the top candidates at
every position (`logprobs`), for each arm. Two things are read from them:

  1. At the position where two texts first differ, how far apart were the top
     two candidates? (A close call is needed for A.)
  2. At the positions BEFORE that, where every arm has read exactly the same
     text, how much do the probabilities themselves differ between arms?

For the second question a number alone means nothing, so there are two control
arms that use the same algorithm as "draft-0":

  draft-0-again        the very same settings a second time, on a fresh server.
                       Any shift here is run-to-run noise.
  draft-0-margin-640   drafting off, but one more layer's weights on the GPU
                       instead of the CPU. Same arithmetic, done by a different
                       device in a different order. Any shift here is what
                       "rounding" looks like on this model.

If drafting moves the probabilities about as much as the margin control does,
explanation A is enough. If it moves them much more, it is B.

Guess, written before the controls were run: the repeat shifts nothing, the
margin control shifts well under one percentage point, and drafting shifts
several points (the first run of this script already showed 7 to 11). So B.
"""
from __future__ import annotations

import dataclasses
import http.client
import json
import math
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from paddock.backend import BackendError, OllamaBackend                              # noqa: E402
from paddock.config import config_path_from, load_config                             # noqa: E402
from paddock.gpulock import GpuBusy, GpuLock, GpuLockError                           # noqa: E402
from paddock.runner import (PreflightError, refuse_if_gpu_in_use, refuse_if_gpu_memory_taken,  # noqa: E402
                            refuse_if_stop_file_is_left, wait_for_gpu_to_empty)
from paddock.server import PrivateServer                                             # noqa: E402
from paddock.watchdog import Watchdog, host_sample, wait_for_memory                  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
TOKENS = 48
BASE = "draft-0"
LOAD_TRIES = 4            # about one model load in five fails on this PC
# name, model options, environment of the private server
ARMS: list[tuple[str, dict, dict[str, str]]] = [
    ("draft-0", {"draft_num_predict": 0}, {}),
    ("draft-2", {"draft_num_predict": 2}, {}),
    ("draft-4", {"draft_num_predict": 4}, {}),
    ("draft-0-again", {"draft_num_predict": 0}, {}),
    ("draft-0-margin-640", {"draft_num_predict": 0}, {"LLAMA_ARG_FIT_TARGET": "640"}),
]


def ask(port: int, model: str, prompt: str, options: dict) -> dict:
    body = {"model": model, "stream": False, "think": False, "keep_alive": "5m",
            "messages": [{"role": "user", "content": prompt}],
            "logprobs": True, "top_logprobs": 4,
            "options": {"num_ctx": 8192, "temperature": 0, "seed": 7, "num_predict": TOKENS, **options}}
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=600)
    try:
        conn.request("POST", "/api/chat", body=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        resp = conn.getresponse()
        raw = resp.read()
        if resp.status >= 400:
            raise RuntimeError(f"HTTP {resp.status}: {raw[:300]!r}")
        return json.loads(raw)
    finally:
        conn.close()


def probabilities(entry: dict) -> dict[str, float]:
    return {t["token"]: math.exp(t["logprob"]) for t in entry.get("top_logprobs") or []}


def show(entry: dict) -> str:
    tops = sorted(probabilities(entry).items(), key=lambda kv: -kv[1])[:3]
    return "  ".join(f"{token!r} {100 * p:.1f}%" for token, p in tops)


def compare(base: list[dict], other: list[dict]) -> dict:
    """How far two runs agree, and how much their probabilities differ where they read the same text."""
    fork = next((i for i, (a, b) in enumerate(zip(base, other)) if a["token"] != b["token"]), None)
    # Up to and INCLUDING the fork position both runs have read exactly the same tokens.
    last = min(len(base), len(other)) - 1 if fork is None else fork
    shifts = []
    for i in range(last + 1):
        a, b = probabilities(base[i]), probabilities(other[i])
        shared = set(a) & set(b)
        shifts.append(max((abs(b[t] - a[t]) for t in shared), default=0.0))
    return {"fork": fork, "compared": last + 1,
            "largest_shift_points": round(100 * max(shifts, default=0.0), 2),
            "positions_over_1_point": sum(s > 0.01 for s in shifts)}


class Stopped(RuntimeError):
    """The watchdog, the STOP file or a shortage of memory ended the script."""


def ask_watched(abort: threading.Event, port: int, model: str, prompt: str, options: dict) -> dict:
    """`ask`, but the watchdog can end the wait: the request runs in a helper thread."""
    box: list[dict | BaseException] = []

    def work() -> None:
        try:
            box.append(ask(port, model, prompt, options))
        except BaseException as exc:  # noqa: BLE001 - handed to the caller's thread below
            box.append(exc)

    worker = threading.Thread(target=work, daemon=True, name="neartie-ask")
    worker.start()
    while worker.is_alive() and not abort.is_set():
        worker.join(0.25)
    if not box:
        raise Stopped("stopped while the model was loading or writing")
    if isinstance(box[0], BaseException):
        raise box[0]
    return box[0]


def one_arm(cfg, abort: threading.Event, name: str, options: dict, env: dict[str, str], prompt: str,
            log_path: Path) -> list[dict]:
    """Token probabilities for one arm, from a private server of its own. Stopped if memory is short."""
    for attempt in range(1, LOAD_TRIES + 1):
        # Before EVERY load, also a retry: never load the model into a PC without
        # room for it (lab notebook, E11). The wait lets a server that was just
        # stopped hand its memory back.
        short = wait_for_memory(cfg.guard, ROOT, 45.0)
        if short:
            raise Stopped("the model was not loaded: " + short)
        if abort.is_set():
            raise Stopped("stopped before a load")
        server = PrivateServer(dict(env), log_path.with_suffix(f".{name}{'r' * (attempt - 1)}.server.log"))
        backend = OllamaBackend(dataclasses.replace(cfg.model, host=server.host))
        started = False
        try:
            server.start()
            started = True
            answer = ask_watched(abort, server.port, cfg.model.model, prompt, options)
            print(f"{name}: text starts {answer.get('message', {}).get('content', '')[:60]!r}")
            return answer.get("logprobs") or []
        except (RuntimeError, OSError, ValueError, BackendError, http.client.HTTPException) as exc:
            if isinstance(exc, Stopped):
                raise
            print(f"{name}: attempt {attempt} of {LOAD_TRIES} failed: {str(exc)[:160]}")
        finally:
            try:
                # After an alarm the server is ended at once: an unload request
                # can wait a minute behind a load that is still running.
                if started and not abort.is_set():
                    backend.unload()
            finally:
                server.stop()           # a fresh server for the next try: nothing of the crash is carried over
            time.sleep(3)
    raise Stopped(f"{name} did not load in {LOAD_TRIES} tries")


def main() -> int:
    cfg = load_config(config_path_from(sys.argv[1:]))
    prompt = (ROOT / "bench" / "prompts" / "essay.txt").read_text(encoding="utf-8")
    out_path = ROOT / "bench" / "results" / f"e02c-neartie-{time.strftime('%Y%m%d-%H%M%S')}.json"
    lock = GpuLock(cfg.guard) if cfg.guard.use_gpu_lock else None
    abort = threading.Event()
    # The same guard as a real run: RAM, virtual memory, disk, GPU temperature,
    # the STOP file and the lock, looked at four times a second, because this
    # script does little else than load the model.
    dog = Watchdog(cfg.guard, abort, None, [ROOT / "STOP"], ROOT, lock_held=lock.held if lock else None)
    dog.poll_s = 0.25
    results: dict[str, list[dict]] = {}
    stopped = ""
    vram_before: float | None = None
    try:
        refuse_if_stop_file_is_left()
        refuse_if_gpu_in_use(cfg)
        if lock:
            lock.acquire()
        refuse_if_gpu_memory_taken(cfg)
        vram_before = host_sample(ROOT).get("vram_used_mb")
        dog.start()
        for name, options, env in ARMS:
            results[name] = one_arm(cfg, abort, name, options, env, prompt, out_path)
            print(f"{name}: {len(results[name])} tokens with probabilities")
            # Saved after every arm: a later failure must not cost what was measured.
            out_path.write_text(json.dumps(results, indent=1), encoding="utf-8")
    except (GpuBusy, GpuLockError, PreflightError) as exc:
        print("not started:", exc)
        return 2
    except Stopped as exc:
        stopped = dog.reason or str(exc)
    except KeyboardInterrupt:
        stopped = "Ctrl+C"
    finally:
        dog.stop()
        if vram_before is not None:
            # The lock says "the GPU is free". Look whether it is, as a run does.
            gpu = wait_for_gpu_to_empty(vram_before)
            if gpu.get("emptied") is False:
                print(f"WARNING: GPU memory did not go back to its starting level ({gpu})")
        if lock:
            lock.release()
    if stopped:
        print(f"\nINCOMPLETE: stopped ({stopped}). Arms measured: {sorted(results)}. "
              "Do not draw conclusions from a part of the arms.")
        return 3
    out_path.write_text(json.dumps(results, indent=1), encoding="utf-8")
    print("raw data:", out_path, "\n")
    if not all(results.get(name) for name, _, _ in ARMS):
        print("This server returned no token probabilities, so the question stays open.")
        return 2

    base = results[BASE]
    print(f"Each arm against {BASE} (drafting off):")
    print(f"   {'arm':<20} {'same tokens until':>18} {'positions compared':>19} "
          f"{'largest shift':>14} {'positions shifted > 1 point':>28}")
    for name, _, _ in ARMS[1:]:
        c = compare(base, results[name])
        until = "the end" if c["fork"] is None else f"token {c['fork'] + 1}"
        print(f"   {name:<20} {until:>18} {c['compared']:>19} {c['largest_shift_points']:>11.1f} pt "
              f"{c['positions_over_1_point']:>28}")
    print()
    for name, _, _ in ARMS[1:]:
        other = results[name]
        fork = compare(base, other)["fork"]
        if fork is None:
            continue
        print(f"{BASE} and {name} part ways at token {fork + 1}:")
        print(f"   {BASE} wrote {base[fork]['token']!r}; its candidates were:      {show(base[fork])}")
        print(f"   {name} wrote {other[fork]['token']!r}; its candidates were:      {show(other[fork])}")
    print(f"\nHow close were the top two candidates at every position, in {BASE}? The five closest:")
    gaps = []
    for i, entry in enumerate(base):
        tops = sorted(probabilities(entry).values(), reverse=True)
        if len(tops) >= 2:
            gaps.append((tops[0] - tops[1], i))
    for gap, i in sorted(gaps)[:5]:
        print(f"   token {i + 1:>3} {base[i]['token']!r:>14}: gap {100 * gap:5.1f} percentage points   {show(base[i])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
