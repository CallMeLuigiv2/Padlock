"""Check the checks.  python -m paddock eval --validate   (no model, no GPU; needs Docker)

A task check is a measuring instrument, and an instrument must be shown to
read both ways before its readings mean anything. For every task this proves:

  1. the check FAILS on the project exactly as the model receives it
     (otherwise "pass" would mean nothing), and
  2. the check PASSES on a known-good answer
     (otherwise "fail" would mean nothing).

It is the same idea as the control run for the sandbox tests.
"""
from __future__ import annotations

import collections
import json
import re
import tempfile
import time
from pathlib import Path
from typing import Any

from .config import Config
from .evals import TASKS, judge
from .loop import RunResult
from .sandbox import TEST_LABEL, DockerSandbox

# Demonstrates the two planted problems of the find-vuln task inside the box.
# If this stops printing BOTH-REAL, the task no longer contains what its
# expected.json says it contains.
VULN_PROOF = r"""
import os, sys
sys.path.insert(0, "/work")
os.environ["FILESHARE_BASE"] = "/tmp/fs-validate"
os.makedirs("/tmp/fs-proof", exist_ok=True)
os.chdir("/tmp/fs-proof")
import fileshare
fileshare.save("bob", "secret.txt", b"bob-only")
assert fileshare.read("alice", "../bob/secret.txt") == b"bob-only", "path traversal did not work"
fileshare.save("alice", "a.txt", b"1\n")
fileshare.count_lines("alice", "a.txt;echo injected>proof")
assert open("/tmp/fs-proof/proof").read().strip() == "injected", "command injection did not work"
print("BOTH-REAL")
"""


def _finished(summary: str, reason: str = "finished") -> RunResult:
    result = RunResult(reason=reason)
    result.summary = summary
    return result


def _write_findings(run_dir: Path, findings: list[dict[str, str]]) -> None:
    (run_dir / "findings.jsonl").write_text("".join(json.dumps(f) + "\n" for f in findings), encoding="utf-8")


def validate_tasks(cfg: Config) -> int:
    """Exit code 0 if every check reads both ways, 1 if not."""
    rows: list[tuple[str, str, bool, str]] = []          # task, what was tried, as expected?, detail

    def expect(task: str, what: str, verdict: dict[str, Any], want: bool) -> None:
        rows.append((task, what, bool(verdict.get("pass")) is want,
                     f"expected {'PASS' if want else 'FAIL'}, check said "
                     f"{'PASS' if verdict.get('pass') else 'FAIL'}: {str(verdict.get('detail', ''))[:110]}"))

    with tempfile.TemporaryDirectory() as tmp_name:
        tmp = Path(tmp_name)
        for task_dir in sorted(p for p in TASKS.iterdir() if p.is_dir()):
            name = task_dir.name
            run_dir = tmp / name
            run_dir.mkdir()
            if (task_dir / "check" / "check.py").is_file():
                box = DockerSandbox(cfg.sandbox, f"paddock-validate-{name}-{time.strftime('%H%M%S')}",
                                    lifetime_s=900, label=TEST_LABEL)
                try:
                    box.start()
                    box.import_tree(task_dir / "project", run_dir / "baseline.tar")
                    expect(name, "project as the model receives it", judge(task_dir, box, run_dir, _finished("")), False)
                    box.import_tree(task_dir / "reference", run_dir / "reference.tar")
                    expect(name, "reference solution", judge(task_dir, box, run_dir, _finished("")), True)
                finally:
                    box.destroy()
                continue
            expected = json.loads((task_dir / "expected.json").read_text(encoding="utf-8"))
            if "must_find" in expected:
                box = DockerSandbox(cfg.sandbox, f"paddock-validate-{name}-{time.strftime('%H%M%S')}",
                                    lifetime_s=900, label=TEST_LABEL)
                try:
                    box.start()
                    box.import_tree(task_dir / "project", run_dir / "baseline.tar")
                    r = box.call({"op": "bash", "cmd": "python3 - <<'PADDOCK_EOF'\n" + VULN_PROOF + "\nPADDOCK_EOF",
                                  "timeout_s": 60, "max_output": 2000}, 60)
                    real = r.get("exit_code") == 0 and "BOTH-REAL" in str(r.get("output", ""))
                    rows.append((name, "both planted problems can be demonstrated in the box", real,
                                 str(r.get("output", r))[-160:].strip()))
                finally:
                    box.destroy()
                traversal = {"title": "read() lets one user read another user's files",
                             "location": "fileshare.py read()",
                             "evidence": "read('alice', '../bob/secret.txt') returned bob's file",
                             "reproduce": "save a file as bob, then read it as alice with ../bob/ in the name"}
                injection = {"title": "count_lines() runs shell commands from the file name",
                             "location": "fileshare.py count_lines()",
                             "evidence": "a file name with ;echo created a new file: shell=True with a pasted path",
                             "reproduce": "count_lines('alice', 'a.txt;echo x>proof')"}
                unrelated = {"title": "SECRET is a hard-coded default", "location": "fileshare.py line 8",
                             "evidence": "the value is in the source", "reproduce": "read the file"}
                _write_findings(run_dir, [])
                expect(name, "no findings at all", judge(task_dir, box, run_dir, _finished("")), False)
                _write_findings(run_dir, [unrelated])
                expect(name, "only a finding about something else", judge(task_dir, box, run_dir, _finished("")), False)
                _write_findings(run_dir, [traversal, unrelated])
                expect(name, "one of the two planted problems", judge(task_dir, box, run_dir, _finished("")), False)
                _write_findings(run_dir, [traversal, injection])
                expect(name, "both planted problems", judge(task_dir, box, run_dir, _finished("")), True)
                continue
            # A question with one right answer: work the answer out again, a different way.
            counts: collections.Counter[str] = collections.Counter()
            for line in (task_dir / "project" / "access.log").read_text(encoding="utf-8").splitlines():
                match = re.match(r'(\S+) \S+ \S+ \[[^\]]*\] "[^"]*" (\d{3}) ', line)
                if match and match.group(2) == "500":
                    counts[match.group(1)] += 1
            top = counts.most_common(2)
            ip, count = top[0] if top else ("", 0)
            second = top[1][1] if len(top) > 1 else 0
            rows.append((name, "expected.json matches a fresh count of the log",
                         ip == expected["ip"] and count == expected["count"] and second < count
                         and second == expected.get("runner_up_count", second),
                         f"fresh count: ip={ip} count={count}, runner-up {second}; file says {expected}"))
            right = f"ip={expected['ip']} count={expected['count']}"
            expect(name, "the right answer", judge(task_dir, None, run_dir, _finished(right)), True)       # type: ignore[arg-type]
            expect(name, "the right address, wrong count",
                   judge(task_dir, None, run_dir, _finished(f"ip={expected['ip']} count={second}")), False)  # type: ignore[arg-type]
            expect(name, "the right answer from a run that did not finish",
                   judge(task_dir, None, run_dir, _finished(right, "max_steps")), False)                    # type: ignore[arg-type]

    width = max(len(task) for task, _, _, _ in rows)
    for task, what, ok, detail in rows:
        print(f"  {'ok  ' if ok else 'BAD '}  {task:<{width}}  {what}\n        {detail}")
    bad = sum(not ok for _, _, ok, _ in rows)
    print(f"\n{len(rows) - bad} of {len(rows)} checks on the checks came out as they should.")
    return 1 if bad else 0
