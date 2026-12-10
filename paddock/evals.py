"""The quality gate: does a setting change make the model WORSE at real work?

A speed result on its own proves nothing. A setting that doubles tokens per
second and halves the number of tasks solved is a loss. So every candidate
setting is run through the same small set of tasks, each with a pass/fail
check that a script decides, not a person and not the model.

    evals/tasks/<name>/task.txt        what the model is asked
    evals/tasks/<name>/project/        copied into the box as /work
    evals/tasks/<name>/check/check.py  hidden check, copied in AFTER the model stops
    evals/tasks/<name>/expected.json   for checks done on the host (findings, answers)

The check files never exist in the box while the model works, so it cannot
read the answers or edit the tests that judge it. Before a check runs, every
process the model left behind is killed, and the check runs in Python's
isolated mode, so start-up files planted in the home folder are not loaded.

What this does NOT defend against: the check imports the model's own code (that
is the thing being tested), and code that runs inside the judge can lie to it.
A model that sets out to cheat the check could. These tasks measure whether a
setting makes the model worse at honest work; they are not a security boundary.
The full transcript of every attempt is kept, so any pass can be audited.
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from .config import Config
from .loop import RunResult
from .runner import ROOT, PreflightError, run_task
from .sandbox import DockerSandbox
from .textsafe import visible
from .watchdog import wait_for_memory

TASKS = ROOT / "evals" / "tasks"
RESULTS = ROOT / "evals" / "results"
FINDING_FIELDS = ("title", "location", "evidence", "reproduce")   # what the model wrote, not our bookkeeping
# Endings that say something about the PC or the harness and nothing about the model.
STOPS_CAMPAIGN = ("setup_failed", "aborted")       # memory, GPU, STOP file, Ctrl+C: the next attempt would meet it too
VOID = ("harness_error", "backend_error")          # this attempt is not scored; the campaign goes on
BETWEEN_ATTEMPTS_S = 60.0     # how long to wait for the last attempt's memory to come back


def judge(task_dir: Path, sandbox: DockerSandbox, run_dir: Path, result: RunResult) -> dict[str, Any]:
    """Pass or fail for one finished attempt. Called while the box is still alive."""
    if (task_dir / "check" / "check.py").is_file():
        sandbox.reset()        # nothing the model started may still be running when the check does
        sandbox.import_tree(task_dir / "check", run_dir / "check.tar", dest="/work/.check")
        r = sandbox.call({"op": "bash", "cmd": "python3 -I /work/.check/check.py", "timeout_s": 120,
                          "max_output": 2000}, 120)
        return {"pass": r.get("ok") is True and r.get("exit_code") == 0 and r.get("timed_out") is False,
                "detail": str(r.get("output", r))[:300]}
    expected = json.loads((task_dir / "expected.json").read_text(encoding="utf-8"))
    if "must_find" in expected:
        wanted: dict[str, list[str]] = expected["must_find"]
        if not wanted:
            raise ValueError(f"{task_dir.name}: must_find is empty, so every answer would pass")
        findings: list[dict[str, Any]] = []
        findings_path = run_dir / "findings.jsonl"
        if findings_path.exists():
            for line in findings_path.read_text(encoding="utf-8").splitlines():
                try:
                    record = json.loads(line)
                except ValueError:
                    continue
                if isinstance(record, dict):
                    findings.append(record)
        texts = [" ".join(str(f.get(k, "")) for k in FINDING_FIELDS) for f in findings]
        found = {name: any(re.search(pat, t, re.IGNORECASE) for t in texts for pat in patterns)
                 for name, patterns in wanted.items()}
        return {"pass": all(found.values()), "findings": len(findings),
                "detail": f"{len(findings)} finding(s); " + json.dumps(found)}
    # An answer only counts if the model ended the task itself, with finish.
    summary = result.summary if result.reason == "finished" else ""
    ips = re.findall(r"ip=([0-9.]+[0-9])", summary)
    counts = re.findall(r"count=(\d+)", summary)
    ok = bool(ips and counts and ips[-1] == expected["ip"] and int(counts[-1]) == expected["count"])
    return {"pass": ok, "detail": f"answered ip={ips[-1] if ips else None} count={counts[-1] if counts else None}"
                                  f" ({result.reason})"}


def _save(path: Path, label: str, cfg: Config, rows: list[dict[str, Any]], complete: bool) -> None:
    """Written after EVERY attempt, so a stopped campaign keeps what it measured."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"label": label, "complete": complete, "config": cfg.as_dict(), "rows": rows},
                              indent=2), encoding="utf-8")
    os.replace(tmp, path)


def run_evals(cfg: Config, label: str, only: list[str] | None = None, repeat: int = 1) -> int:
    """Exit code: 0 all passed, 1 some failed, 2 could not run, 130 stopped by Ctrl+C."""
    tasks = sorted(p for p in TASKS.iterdir() if p.is_dir() and (not only or p.name in only))
    if not tasks:
        print(f"no task matches {only}. Tasks: {sorted(p.name for p in TASKS.iterdir() if p.is_dir())}")
        return 2
    RESULTS.mkdir(parents=True, exist_ok=True)
    out = RESULTS / f"{time.strftime('%Y%m%d-%H%M%S')}-{label}.json"
    rows: list[dict[str, Any]] = []
    code = 0
    try:
        for attempt in range(repeat):          # round by round, so drift hits every task equally
            for task_dir in tasks:
                task = (task_dir / "task.txt").read_text(encoding="utf-8").strip()
                if rows:
                    # The attempt before this one stopped its model server a moment
                    # ago, and Windows needs a few seconds to hand 10 GB of RAM
                    # back. Without this wait the memory check of the next attempt
                    # can run in that gap and refuse a PC that has plenty of room
                    # (it did, on 2026-12-10: 13,563 MB free at the check, 14,500
                    # needed, and 19,275 MB free a few seconds later).
                    # Only a wait: if the room is still not there afterwards, the
                    # run's own check refuses as before.
                    short = wait_for_memory(cfg.guard, ROOT, BETWEEN_ATTEMPTS_S)
                    if short:
                        print(f"[{label}] waited {BETWEEN_ATTEMPTS_S:.0f} s for memory to come back: {short}",
                              flush=True)
                print(f"[{label}] {task_dir.name} (attempt {attempt + 1}) ...", flush=True)
                result, run_dir = run_task(
                    cfg, task, task_dir / "project", label=f"eval-{label}-{task_dir.name}", echo=False,
                    after=lambda box, rd, res, td=task_dir: judge(td, box, rd, res))
                if result.reason.startswith(STOPS_CAMPAIGN):
                    # The model or the sandbox could not be started, or the watchdog
                    # ended the run. That says nothing about the model's ability, so
                    # it must not be scored as a failed task.
                    raise PreflightError(result.reason)
                try:
                    summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    summary = {}
                check = summary.get("check") or {"pass": False, "detail": "no check ran: " + result.reason}
                void = result.reason.startswith(VOID)     # the model server or the harness broke: not the model's doing
                turns = summary.get("turns") or []
                gen_ms = sum(t.get("gen_ms", 0) for t in turns)
                row = {
                    "task": task_dir.name, "attempt": attempt + 1, "pass": bool(check.get("pass")) and not void,
                    "void": void,
                    "detail": str(check.get("detail", "")), "reason": result.reason, "steps": result.steps,
                    "gen_tokens": result.gen_tokens, "wall_s": result.wall_s, "tool_calls": result.tool_calls,
                    "tool_errors": result.tool_errors, "findings": check.get("findings"),
                    "gen_tps": round(sum(t.get("gen_tokens", 0) for t in turns) / (gen_ms / 1000), 1) if gen_ms else 0,
                    "prompt_tokens": sum(t.get("prompt_tokens", 0) for t in turns),
                    "cached_tokens": sum(t.get("cached_tokens", 0) for t in turns),
                    "prompt_s": round(sum(t.get("prompt_ms", 0) for t in turns) / 1000, 1),
                    "gen_s": round(gen_ms / 1000, 1), "run_dir": run_dir.name,
                    "teardown_problems": summary.get("teardown_problems") or [],
                }
                rows.append(row)
                _save(out, label, cfg, rows, complete=False)
                # `detail` can hold text the model's own code printed: never raw to a terminal.
                print(f"    {'VOID' if void else 'PASS' if row['pass'] else 'FAIL'}  {visible(result.reason)}, "
                      f"{result.steps} turns, {result.gen_tokens} tokens, {result.wall_s}s  "
                      f"{visible(row['detail'][:120])}", flush=True)
    except PreflightError as exc:
        print("stopped, the last attempt is not scored:", visible(str(exc)))
        code = 2
    except KeyboardInterrupt:
        print("stopped by Ctrl+C; results so far are kept")
        code = 130
    _save(out, label, cfg, rows, complete=code == 0)
    scored = [r for r in rows if not r["void"]]
    passed = sum(r["pass"] for r in scored)
    voided = len(rows) - len(scored)
    print(f"\n[{label}] {passed} of {len(scored)} passed"
          + (f" ({voided} more attempt(s) not scored: the model server or the harness failed)" if voided else "")
          + f", {sum(r['wall_s'] for r in rows):.0f}s in total, "
          f"{sum(r['gen_tokens'] for r in rows)} tokens written -> {out}")
    return code or (0 if scored and passed == len(scored) and not voided else 1)
