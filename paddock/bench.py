"""Speed experiments, run like experiments.

One experiment = one question, one thing changed between "arms", everything
else held still. The file that describes it (bench/experiments/*.toml) states
the question and the guess BEFORE the run, so the result can prove the guess wrong.

How the measuring is kept honest:

  * Own server. Each block of trials gets a fresh, private `ollama serve` on
    port 11435 with its own log file. No leftover state from the arm before,
    and the log says how the model was split between GPU and CPU.
  * Warm-up. The first request of a block loads the model and fills caches. It
    is recorded as the load time and never counted as a trial.
  * Mirrored order (A B C then C B A). The PC drifts during a run: it heats
    up, a browser tab wakes. Running each arm once early and once late makes
    slow drift hit every arm equally instead of favouring whoever went first.
  * Raw data kept. Every trial is one line in bench/results/*.jsonl. Tables
    are made from that file, so any number can be re-derived.
  * The GPU lock and the host watchdog are on, as in a real run: the watchdog
    looks at memory four times a second while a block's model loads, and no
    block is started unless there is room in memory for the model.
"""
from __future__ import annotations

import dataclasses
import hashlib
import json
import os
import platform
import statistics
import subprocess
import threading
import time
import tomllib
from pathlib import Path
from typing import Any

from .backend import Aborted, BackendError, OllamaBackend
from .config import Config, ModelConfig
from .gpulock import GpuBusy, GpuLock
from .runner import (ROOT, PreflightError, models_in_tray, refuse_if_gpu_memory_taken,
                     refuse_if_stop_file_is_left, wait_for_gpu_to_empty)
from .server import PrivateServer
from .watchdog import Watchdog, host_sample, wait_for_memory

BENCH = ROOT / "bench"
MAX_TRIES = 3


def _wait_for_free_vram(baseline_mb: float, limit_s: float = 45.0) -> float:
    """Wait until the GPU memory of the previous block has been given back.

    A new model server started while the old one is still letting go of its GPU
    memory measures the wrong amount of free memory, and can fail to start.
    Returns the seconds waited.
    """
    started = time.perf_counter()
    while time.perf_counter() - started < limit_s:
        used = host_sample(ROOT).get("vram_used_mb")
        if used is None or used <= baseline_mb + 400:
            break
        time.sleep(1.0)
    return round(time.perf_counter() - started, 1)


def _mirrored(arms: list[dict[str, Any]], order: str) -> list[dict[str, Any]]:
    return arms + arms[::-1] if order == "abba" else arms + arms


def _conversation(turn: int, blocks: list[str], bust: bool) -> list[dict[str, Any]]:
    """History as an agent would build it: same start every turn, one more block at the end.

    With `bust` the system prompt carries a value that changes every turn, the
    way a harness that prints the current time into its prompt would.
    """
    system = "You are a careful assistant. Answer with one short sentence."
    if bust:
        system = f"Request number {turn} at tick {time.perf_counter_ns()}. " + system
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]
    for i in range(turn + 1):
        messages.append({"role": "user", "content": blocks[i % len(blocks)] + f"\n\nSummarise part {i + 1}."})
        if i < turn:
            messages.append({"role": "assistant", "content": f"Part {i + 1} noted."})
    return messages


def run_experiment(spec_path: Path, cfg: Config) -> int:
    with open(spec_path, "rb") as fh:
        spec = tomllib.load(fh)
    name = spec["name"]
    arms: list[dict[str, Any]] = spec["arm"]
    trials = int(spec.get("trials", 6))
    per_block = max((trials + 1) // 2, 1)     # every arm gets two blocks; an odd number is rounded UP
    kind = spec.get("kind", "single")
    prompt = (BENCH / spec["prompt"]).read_text(encoding="utf-8")
    base_options = {**spec.get("base", {})}
    out_path = BENCH / "results" / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    main = OllamaBackend(cfg.model)
    busy = models_in_tray(cfg)             # None = your Ollama is not running, which is fine
    if busy:
        print(f"not started: a model is loaded in the main Ollama ({busy}); two copies will not fit.")
        return 2

    def of_tray(ask: Any) -> Any:
        """A fact for the header, from your own Ollama if it is running."""
        try:
            return ask()
        except BackendError:
            return None

    abort = threading.Event()
    lock = GpuLock(cfg.guard) if cfg.guard.use_gpu_lock else None
    dog = Watchdog(cfg.guard, abort, None, [ROOT / "STOP"], ROOT, lock_held=lock.held if lock else None)
    server: PrivateServer | None = None
    rows = 0
    stopped = ""
    planned = finished = given_up = 0
    baseline_vram: float | None = None      # GPU memory in use before the first block
    try:
        refuse_if_stop_file_is_left()
        if lock:
            lock.acquire()
        refuse_if_gpu_memory_taken(cfg)     # something that is not Ollama may be using the GPU
        dog.start()
        with open(out_path, "a", encoding="utf-8", newline="\n") as sink:
            def write(record: dict[str, Any]) -> None:
                sink.write(json.dumps(record, ensure_ascii=True) + "\n")
                sink.flush()

            write({"kind": "header", "spec": spec, "model": cfg.model.model, "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
                   "ollama": of_tray(main.version), "cpu": platform.processor(), "host": host_sample(ROOT),
                   "model_digest": of_tray(lambda: main.show().get("details") or {})})
            baseline_vram = float(host_sample(ROOT).get("vram_used_mb") or 0)
            plan = list(enumerate(_mirrored(arms, spec.get("order", "abba"))))
            planned = len(plan)
            finished = 0                    # blocks that ran every one of their trials
            given_up = 0                    # blocks that failed MAX_TRIES times (recorded as a result)
            tries: dict[int, int] = {}      # block -> failed attempts so far
            while plan:
                block, arm = plan.pop(0)
                if abort.is_set():
                    # Never end early without saying so (E03 did, and its table looked whole).
                    stopped = dog.reason or "stopped between two blocks"
                    write({"kind": "stopped", "reason": stopped})
                    print("stopped:", stopped)
                    break
                waited = _wait_for_free_vram(baseline_vram)
                # Never load the model into a PC that has no room for it (E11). The
                # wait gives the server of the previous block time to hand its memory back.
                short = wait_for_memory(cfg.guard, ROOT, 45.0)
                if not short:
                    try:
                        # The wait above has a time limit. If the GPU memory of the block
                        # before is still not back (or something else took it), do not load.
                        refuse_if_gpu_memory_taken(cfg)
                    except PreflightError as exc:
                        short = str(exc)
                if short:
                    stopped = "the model was not loaded: " + short
                    write({"kind": "stopped", "reason": stopped})
                    print("stopped:", stopped)
                    break
                options = {**base_options, **arm.get("options", {})}
                think = arm.get("think", spec.get("think", False))
                server = PrivateServer({k: str(v) for k, v in arm.get("env", {}).items()},
                                       out_path.with_suffix(
                                           f".{block}{'r' * tries.get(block, 0)}-{arm['name']}.server.log"))
                backend = OllamaBackend(dataclasses.replace(
                    cfg.model, host=server.host, think=think, options=options,
                    max_tokens_per_turn=int(spec.get("num_predict", 256)), keep_alive="30m"))
                print(f"[{name}] block {block + 1}: {arm['name']}  options={options} env={arm.get('env', {})}")
                started = False                 # only unload a model from a server that is ours
                dog.poll_s = 0.25               # the first request of a block loads the model: look often
                try:
                    server.start()
                    started = True
                    for trial in range(-int(spec.get("warmup", 1)), per_block):
                        if kind == "conversation":
                            turns = int(spec.get("turns", 6))
                            blocks = [prompt[i:i + 2400] for i in range(0, len(prompt), 2400)][:turns] or [prompt]
                            samples = []
                            for t in range(turns):
                                msgs = _conversation(t, blocks, bool(arm.get("bust_prefix")))
                                samples.append((t, backend.chat(msgs, [], abort=abort)))
                        else:
                            text = prompt
                            if spec.get("cache_bust"):
                                text = f"[run {block}-{trial}-{time.perf_counter_ns()}]\n" + prompt
                            samples = [(0, backend.chat([{"role": "user", "content": text}], [], abort=abort))]
                        loaded = backend.loaded()
                        mem = loaded[0] if loaded else {}
                        for turn_no, t in samples:
                            m = t.metrics
                            write({
                                "kind": "trial", "arm": arm["name"], "block": block, "trial": trial, "turn": turn_no,
                                "warmup": trial < 0, **dataclasses.asdict(m),
                                "gen_tps": round(m.gen_tps, 3), "prompt_tps": round(m.prompt_tps, 2),
                                "text_sha": hashlib.sha256((t.thinking + "|" + t.content).encode()).hexdigest()[:16],
                                "text_chars": len(t.content) + len(t.thinking),
                                "model_bytes": mem.get("size"), "model_vram_bytes": mem.get("size_vram"),
                                "context_length": mem.get("context_length"),
                                # Only when the experiment is ABOUT the text, not just its speed.
                                **({"text": t.content, "thinking_text": t.thinking}
                                   if spec.get("save_text") else {}),
                                **host_sample(ROOT),
                            })
                            rows += 1
                        dog.poll_s = cfg.guard.poll_s       # the model is loaded now
                        last = samples[-1][1].metrics
                        print(f"    trial {trial:>2}: {last.gen_tps:6.1f} tok/s gen, {last.prompt_tps:7.1f} tok/s prompt, "
                              f"first text {last.ttft_ms / 1000:5.2f}s, load {last.load_ms / 1000:5.1f}s")
                    finished += 1
                except BackendError as exc:
                    # An arm the server rejects (an option it does not know, a split
                    # that does not fit) is a RESULT, not a crash: record it and go on.
                    # A failure can also be a one-off (on this PC about one model load in
                    # six dies with a CUDA error), so each block gets up to three tries.
                    # Every failure stays in the data.
                    tries[block] = tries.get(block, 0) + 1
                    again = tries[block] < MAX_TRIES
                    write({"kind": "arm_failed", "arm": arm["name"], "block": block, "error": str(exc)[:500],
                           "will_retry": again, "waited_for_vram_s": waited})
                    print(f"    arm failed ({'will try again' if again else 'giving up on this block'}): "
                          f"{str(exc)[:200]}")
                    if again:
                        plan.insert(0, (block, arm))
                    else:
                        given_up += 1
                finally:
                    try:
                        # After an alarm the server is ended at once: an unload
                        # request can wait a minute behind a load still running.
                        if started and not abort.is_set():
                            backend.unload()
                    finally:
                        server.stop()
                        server = None
    except (GpuBusy, PreflightError) as exc:
        print("not started:", exc)
        return 2
    except (Aborted, KeyboardInterrupt):
        stopped = dog.reason or "Ctrl+C"
        print("stopped:", stopped)
    finally:
        if server is not None:
            server.stop()
        dog.stop()
        if lock:
            # The lock says "the GPU is free". Look whether it is, as a run does.
            gpu = wait_for_gpu_to_empty(baseline_vram) if baseline_vram is not None else {}
            if gpu.get("emptied") is False:
                print(f"WARNING: GPU memory did not go back to its starting level ({gpu})")
            lock.release()
    if not stopped and finished < planned:
        # Whatever the reason, fewer blocks gave data than were planned. A block
        # that failed three times is a result, but the comparison is not whole.
        stopped = (f"{finished} of {planned} blocks gave data"
                   + (f"; {given_up} failed {MAX_TRIES} times" if given_up else ""))
    print(f"\n{rows} rows -> {out_path}\n")
    print(report_table(out_path))
    if stopped:
        print(f"\nINCOMPLETE: the experiment was stopped ({stopped}). Do not draw conclusions from this table.")
        return 3
    return 0


def _stat(values: list[float]) -> str:
    if not values:
        return "-"
    return f"{statistics.median(values):.1f} [{min(values):.1f}-{max(values):.1f}]"


def load_trials(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    header: dict[str, Any] = {}
    trials: list[dict[str, Any]] = []
    failed: list[dict[str, Any]] = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try:
                rec = json.loads(line)
            except ValueError:
                continue            # a last line cut short by a kill
            if rec.get("kind") == "header":
                header = rec
            elif rec.get("kind") == "trial":
                trials.append(rec)
            elif rec.get("kind") == "arm_failed":
                failed.append(rec)
                # Rows of a broken attempt are never counted. If the block is run
                # again they would be counted twice; if it is given up, half a
                # block would sit in the table beside a whole one.
                trials = [t for t in trials if t["block"] != rec["block"]]
    return header, trials, failed


def _uneven(spec: dict[str, Any], trials: list[dict[str, Any]]) -> list[str]:
    """Say so when the arms do not stand on the same amount of data.

    Every arm is planned to get two blocks with the same number of counted
    trials. A lost block or a run that ended early breaks the mirrored order,
    and a table that looks whole would hide it.
    """
    per_arm: dict[str, dict[int, set[int]]] = {a["name"]: {} for a in spec.get("arm", [])}
    for t in trials:
        if not t["warmup"]:
            per_arm.setdefault(t["arm"], {}).setdefault(t["block"], set()).add(t["trial"])
    shape = {arm: sorted(len(ids) for ids in blocks.values()) for arm, blocks in per_arm.items()}
    whole = all(len(counts) == 2 for counts in shape.values()) and len({tuple(c) for c in shape.values()}) <= 1 \
        and all(c[0] == c[-1] for c in shape.values() if c)
    if whole or not shape:
        return []
    parts = [f"{arm}: {sum(counts)} counted in {len(counts)} block(s)" for arm, counts in shape.items()]
    return ["UNEVEN DATA (planned: 2 blocks per arm, the same number of trials in each): " + "; ".join(parts)]


def report_table(path: Path) -> str:
    """Median [lowest-highest] per arm. Warm-up requests are shown only as the load time."""
    header, trials, failed = load_trials(path)
    spec = header.get("spec", {})
    lines = [f"experiment: {spec.get('name')}   model: {header.get('model')}",
             f"question:   {spec.get('question', '')}",
             f"guess:      {spec.get('hypothesis', '')}", ""]
    arms: list[str] = []
    for t in trials:
        if t["arm"] not in arms:
            arms.append(t["arm"])
    conversation = spec.get("kind") == "conversation"
    if conversation:
        lines.append(f"{'arm':22} {'turn':>4} {'n':>2} {'prompt tok':>10} {'cached':>8} {'prompt s':>18} {'first text s':>18}")
        for arm in arms:
            real = [t for t in trials if t["arm"] == arm and not t["warmup"]]
            for turn in sorted({t["turn"] for t in real}):
                rows = [t for t in real if t["turn"] == turn]
                lines.append(f"{arm:22} {turn + 1:>4} {len(rows):>2} {statistics.median(t['prompt_tokens'] for t in rows):>10.0f} "
                             f"{statistics.median(t['cached_tokens'] for t in rows):>8.0f} "
                             f"{_stat([t['prompt_ms'] / 1000 for t in rows]):>18} "
                             f"{_stat([t['ttft_ms'] / 1000 for t in rows]):>18}")
    else:
        lines.append(f"{'arm':22} {'n':>2} {'gen tok/s':>18} {'prompt tok/s':>22} {'first text s':>16} "
                     f"{'load s':>7} {'GPU %':>6} {'VRAM MiB':>9} {'free RAM':>9} {'texts':>5}")
        for arm in arms:
            real = [t for t in trials if t["arm"] == arm and not t["warmup"]]
            warm = [t for t in trials if t["arm"] == arm and t["warmup"]]
            share = [100 * t["model_vram_bytes"] / t["model_bytes"] for t in real
                     if t.get("model_bytes") and t.get("model_vram_bytes") is not None]
            lines.append(
                f"{arm:22} {len(real):>2} {_stat([t['gen_tps'] for t in real]):>18} "
                f"{_stat([t['prompt_tps'] for t in real if t['prompt_tps'] > 0]):>22} "
                f"{_stat([t['ttft_ms'] / 1000 for t in real]):>16} "
                f"{statistics.median([t['load_ms'] / 1000 for t in warm]) if warm else 0:>7.1f} "
                f"{statistics.median(share) if share else 0:>6.0f} "
                f"{statistics.median([t.get('vram_used_mb', 0) for t in real]) if real else 0:>9.0f} "
                f"{statistics.median([t.get('free_ram_mb', 0) for t in real]) if real else 0:>9.0f} "
                f"{len({t['text_sha'] for t in real}):>5}")
    for f in failed:
        note = "failed once, block was re-run" if f.get("will_retry") else "FAILED"
        lines.append(f"{note}  {f['arm']} (block {f['block'] + 1}): {f['error'][:140]}")
    lines.extend(_uneven(spec, trials))
    lines.append("")
    lines.append("Cells are median [lowest-highest]. Two arms differ only if their ranges do not overlap.")
    return "\n".join(lines)
