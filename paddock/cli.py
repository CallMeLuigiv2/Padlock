"""Command line.  python -m paddock <command>

  doctor                      read-only health check
  sandbox build | test        build the box image | attack the box and report
  run                         give the model a task (and optionally a project copy)
  chat                        talk with the model: you type, it works in the box and answers
  show <run folder>           replay a run or a chat in the terminal
  eval --label NAME           run the task set and score it (the quality gate)
  eval --validate             check the task checks themselves (no model needed)
  bench <experiment.toml>     run a speed experiment
  report <results.jsonl>      table for one experiment's results
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import load_config
from .runner import ROOT, PreflightError, doctor, run_task


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="paddock", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--config", type=Path, help="TOML file with settings to change")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("doctor")
    sb = sub.add_parser("sandbox")
    sb.add_argument("action", choices=["build", "test", "control"])
    run = sub.add_parser("run")
    run.add_argument("--task", required=True, help="the task text, or a path to a text file holding it")
    run.add_argument("--project", type=Path, help="folder to COPY into the sandbox")
    run.add_argument("--label", default="run")
    chat = sub.add_parser("chat")
    chat.add_argument("--project", type=Path, help="folder to COPY into the sandbox")
    chat.add_argument("--label", default="chat")
    chat.add_argument("--think", choices=["off", "low", "medium", "high", "xhigh", "max"],
                      help="how much the model thinks before it answers (default: the config's level)")
    chat.add_argument("--hide-thinking", action="store_true", help="do not show the model's thinking as it arrives")
    chat.add_argument("--idle-minutes", type=float, default=20.0,
                      help="unload the model after this long without a key press (default 20; 0 = never)")
    show = sub.add_parser("show")
    show.add_argument("run_dir", type=Path)
    show.add_argument("--full", action="store_true")
    bench = sub.add_parser("bench")
    bench.add_argument("experiment", type=Path)
    ev = sub.add_parser("eval")
    ev.add_argument("--label", default="unnamed", help="a name for this setting, used in the result file")
    ev.add_argument("--validate", action="store_true",
                    help="no model: prove every task check fails on the unsolved task and passes on a good answer")
    ev.add_argument("--only", nargs="*", help="task names to run (default: all)")
    ev.add_argument("--repeat", type=int, default=1)
    report = sub.add_parser("report")
    report.add_argument("results", type=Path)
    args = parser.parse_args(argv)
    cfg = load_config(args.config)

    if args.cmd == "doctor":
        bad = 0
        for name, ok, detail in doctor(cfg):
            print(f"  {'ok  ' if ok else 'FAIL'}  {name:28} {detail}")
            bad += not ok
        return 1 if bad else 0

    if args.cmd == "sandbox":
        from .sandbox import build_image
        if args.action == "build":
            build_image(cfg.sandbox, ROOT / "sandbox")
            print("built", cfg.sandbox.image)
            return 0
        from .escape_tests import run_all, run_control
        return run_control(cfg) if args.action == "control" else run_all(cfg)

    if args.cmd == "run":
        task = args.task
        try:
            is_file = len(task) < 260 and "\n" not in task and Path(task).is_file()
        except (OSError, ValueError):
            is_file = False          # task text with characters a path cannot hold
        if is_file:
            task = Path(task).read_text(encoding="utf-8")
        try:
            result, run_dir = run_task(cfg, task, args.project, args.label)
        except PreflightError as exc:
            print("not started:", exc)
            return 2
        from .textsafe import visible
        print(f"\nended: {visible(result.reason)}   steps={result.steps}  tokens={result.gen_tokens}  "
              f"time={result.wall_s}s")
        print("folder:", run_dir)
        try:
            problems = json.loads((run_dir / "summary.json").read_text(encoding="utf-8")).get("teardown_problems")
        except (OSError, ValueError):
            problems = ["summary.json could not be read"]
        if problems:
            print("CLEAN-UP PROBLEMS (check `python -m paddock doctor`):")
            for line in problems:
                print("  -", visible(str(line)))      # can quote text that came out of the box
        if result.reason.startswith("setup_failed"):
            return 2                 # nothing ran, same code as "not started"
        return 0 if result.reason == "finished" and not problems else 1

    if args.cmd == "chat":
        from . import chat as chat_mode
        think = None if args.think is None else (False if args.think == "off" else args.think)
        return chat_mode.chat_main(cfg, args.project, args.label, not args.hide_thinking, think,
                                   idle_unload_s=args.idle_minutes * 60)

    if args.cmd == "show":
        from .transcript import render
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        print(render(args.run_dir / "transcript.jsonl", args.full))
        return 0

    if args.cmd == "bench":
        from .bench import run_experiment
        return run_experiment(args.experiment, cfg)

    if args.cmd == "eval":
        if args.validate:
            from .evalcheck import validate_tasks
            return validate_tasks(cfg)
        from .evals import run_evals
        return run_evals(cfg, args.label, args.only, args.repeat)

    if args.cmd == "report":
        from .bench import report_table
        print(report_table(args.results))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
