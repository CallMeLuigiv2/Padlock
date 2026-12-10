"""Tests written for the findings of code review A (docs/reviews/review-A-code.md).

Each test names the weakness it closes. No GPU, no Docker, no WSL.
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import tarfile
import threading
import time
import tracemalloc
from pathlib import Path
from typing import Any

import pytest

from paddock import runner
from paddock.backend import MockBackend, ToolCall, Turn, TurnMetrics
from paddock.config import Config, GuardConfig, SandboxConfig, load_config, size_bytes
from paddock.evals import judge
from paddock.gpulock import GpuBusy
from paddock.loop import RunResult
from paddock.sandbox import SandboxError, file_diff, split_lines, write_patch
from paddock.textsafe import visible
from paddock.tools import Toolbox
from paddock.transcript import Transcript, render
from paddock.watchdog import MAX_BLIND_CHECKS, Watchdog

ROOT = Path(__file__).resolve().parents[1]


def load_module(name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, ROOT / "sandbox" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    before, sys.dont_write_bytecode = sys.dont_write_bytecode, True    # keep sandbox/ (the image's build folder) clean
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = before
    return module


def make_tar(path: Path, files: dict[str, bytes], cut_at: int | None = None) -> Path:
    with tarfile.open(path, "w") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    if cut_at is not None:
        path.write_bytes(path.read_bytes()[:cut_at])
    return path


# ---- text that is safe to look at ---------------------------------------------------------
def test_visible_spells_out_what_would_change_the_display() -> None:
    assert visible("plain text\n\tindented") == "plain text\n\tindented"
    assert visible("\x1b]52;c;ZXZpbA==\x07") == "\\x1b]52;c;ZXZpbA==\\x07"      # OSC 52: set the clipboard
    assert visible("a\u202eb\u2066c\u200bd\ufeffe\u2028f") == "a\\u202eb\\u2066c\\u200bd\\ufeffe\\u2028f"
    assert visible("bad\udcff") == "bad\\udcff"                                  # a name that was not valid UTF-8
    assert visible("naïve 日本語 ✓") == "naïve 日本語 ✓"


def test_replay_cleans_a_hostile_tool_name(tmp_path: Path) -> None:
    log = Transcript(tmp_path / "t.jsonl", 100_000)
    log.event("tool", step=1, name="\x1b]0;pwned\x07\x1b[2J", arguments={}, ok=False, result="no such tool")
    log.close()
    text = render(tmp_path / "t.jsonl")
    assert "\x1b" not in text and "\x07" not in text and "\\x1b]0;pwned" in text


# ---- the change report ------------------------------------------------------------------------
def test_patch_marks_a_missing_final_newline() -> None:
    lines = file_diff("f.txt", b"a\nb", b"a\nb\nc\n", existed=True)
    text = "".join(lines)
    assert "-b\n\\ No newline at end of file\n+b\n+c\n" in text       # used to come out as "-b+b"


def test_patch_splits_on_newline_only() -> None:
    assert split_lines("a\x0cb\u2028c\x85d\ne") == ["a\x0cb\u2028c\x85d\n", "e"]
    assert split_lines("") == [] and split_lines("x\n") == ["x\n"]


def test_patch_escapes_file_content_and_says_so() -> None:
    lines = file_diff("evil.txt", b"", b"red \x1b[31m\nrtl \xe2\x80\xae\n", existed=False)
    text = "".join(lines)
    assert "\x1b" not in text and "\u202e" not in text
    assert "+red \\x1b[31m\n" in text and "+rtl \\u202e\n" in text
    assert lines[0].startswith("# evil.txt: contains control or invisible characters")


def test_patch_of_a_million_tiny_lines_stays_small_in_memory(tmp_path: Path) -> None:
    """Review A, critical: a 1 MB file of newlines became 51 MB of host RAM, with no upper limit."""
    files = {f"junk{i}.txt": b"\n" * 1_000_000 for i in range(8)}
    files["real.py"] = b"print('changed')\n"
    ws = make_tar(tmp_path / "ws.tar", files)
    base = make_tar(tmp_path / "base.tar", {"real.py": b"print('original')\n"})
    tracemalloc.start()
    changes = write_patch(base, ws, tmp_path / "changes.patch")
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    patch = (tmp_path / "changes.patch").read_text(encoding="utf-8")
    assert peak < 20_000_000, f"peak {peak} bytes"
    assert changes["modified"] == ["real.py"] and len(changes["added"]) == 8
    assert "+print('changed')" in patch and patch.count("not shown") == 8
    assert len(patch) < 5000


def test_patch_survives_a_name_that_is_not_valid_text(tmp_path: Path) -> None:
    """Review A: `touch $'\\xff'` made the patch writer crash, so NO change report was written."""
    ws = tmp_path / "ws.tar"
    with tarfile.open(ws, "w") as tar:
        for name, data in [("ok.txt", b"new\n"), ("bad\udcffname", b"x"), ("esc\x1b[2J.txt", b"x")]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    changes = write_patch(None, ws, tmp_path / "changes.patch")
    assert changes["added"] == ["ok.txt"]
    assert any("unusual names" in n for n in changes["notes"])
    assert "+new" in (tmp_path / "changes.patch").read_text(encoding="utf-8")


def test_patch_from_a_cut_archive_keeps_what_was_complete(tmp_path: Path) -> None:
    whole = make_tar(tmp_path / "whole.tar", {"a.txt": b"A\n" * 600, "b.txt": b"B\n" * 600})
    cut = tmp_path / "cut.tar"
    cut.write_bytes(whole.read_bytes()[:2200])                 # ends in the middle of b.txt
    base = make_tar(tmp_path / "base.tar", {"a.txt": b"old\n", "b.txt": b"old\n"})
    changes = write_patch(base, cut, tmp_path / "changes.patch", {"seen": 2})
    assert changes["modified"] == ["a.txt"] and not changes["complete"]
    assert any("cut short" in n for n in changes["notes"])


def test_files_left_in_the_box_are_not_reported_as_deleted(tmp_path: Path) -> None:
    base = make_tar(tmp_path / "base.tar", {"data.bin": b"small\n", "gone.txt": b"x\n"})
    ws = make_tar(tmp_path / "ws.tar", {})
    report = {"seen": 1, "left_out": 1, "left_out_bytes": 40_000_000_000, "left_out_names": ["data.bin"]}
    changes = write_patch(base, ws, tmp_path / "changes.patch", report)
    assert changes["deleted"] == ["gone.txt"] and changes["left_in_sandbox"] == ["data.bin"]
    assert changes["counts"]["left_in_sandbox"] == 1 and not changes["complete"]


def test_patch_size_has_a_ceiling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("paddock.sandbox.MAX_PATCH_BYTES", 3000)
    files = {f"f{i:03}.txt": (f"line {i}\n" * 50).encode() for i in range(40)}
    changes = write_patch(None, make_tar(tmp_path / "ws.tar", files), tmp_path / "changes.patch")
    assert len((tmp_path / "changes.patch").read_text(encoding="utf-8")) < 6000
    assert changes["counts"]["added"] == 40 and any("not shown in the patch" in n for n in changes["notes"])


# ---- the exporter that runs in the box ------------------------------------------------------------
def test_exporter_takes_your_files_first_then_the_smallest(tmp_path: Path) -> None:
    exporter = load_module("exporter")
    sizes = {"src/app.py": 500, "junk-a": 10, "junk-b": 20, "big.bin": 9000, "sparse.bin": 40_000_000_000}
    take, leave = exporter.plan(sizes, ["src/app.py", "not-there.py"], max_file=10_000, max_total=600, max_files=10)
    assert take == ["src/app.py", "junk-a", "junk-b"]          # the project file is first although it is bigger
    assert leave == ["big.bin", "sparse.bin"]
    take, leave = exporter.plan({f"f{i}": 1 for i in range(10)}, [], 100, 100, max_files=3)
    assert len(take) == 3 and len(leave) == 7


def test_exporter_writes_a_bounded_archive_and_a_report(tmp_path: Path) -> None:
    exporter = load_module("exporter")
    work = tmp_path / "work"
    (work / "pkg").mkdir(parents=True)
    (work / ".git").mkdir()
    (work / "pkg" / "app.py").write_bytes(b"print(1)\n")
    (work / "notes.txt").write_bytes(b"n\n")
    (work / "huge.bin").write_bytes(b"\0" * 5000)
    (work / ".git" / "config").write_bytes(b"[core]\n")
    out = io.BytesIO()
    report = exporter.export(str(work), {"first": ["pkg/app.py"], "max_file": 1000, "max_total": 100_000,
                                         "max_files": 100}, out)
    out.seek(0)
    with tarfile.open(fileobj=out, mode="r") as tar:
        names = tar.getnames()
    assert names == ["pkg/app.py", "notes.txt"]
    assert report["written"] == 2 and report["left_out"] == 1 and report["left_out_names"] == ["huge.bin"]
    assert report["left_out_bytes"] == 5000 and report["seen"] == 3


# ---- the tool helper that runs in the box --------------------------------------------------------------
def test_helper_read_never_holds_a_giant_line(tmp_path: Path) -> None:
    helper = load_module("toolhelper")
    f = tmp_path / "long.txt"
    f.write_bytes(b"first\n" + b"y" * 300_000 + b"\nlast\n")
    r = helper.op_read({"path": str(f), "max_bytes": 5000})
    lines = r["text"].split("\n")
    assert r["total_lines"] == 3 and len(lines) == 3
    assert "rest of this long line not shown" in lines[1] and len(lines[1]) < 2200
    assert lines[2].endswith("last")


def test_helper_refuses_things_that_are_not_ordinary_files(tmp_path: Path) -> None:
    helper = load_module("toolhelper")
    with pytest.raises(ValueError, match="is a directory"):
        helper.op_read({"path": str(tmp_path), "max_bytes": 100})
    with pytest.raises(ValueError, match="not an ordinary file"):
        helper.op_write({"path": str(tmp_path), "content": "x"})
    f = tmp_path / "a.txt"
    f.write_text("hello\n", encoding="utf-8")
    with pytest.raises(ValueError, match="old_text is empty"):
        helper.op_edit({"path": str(f), "old": "", "new": "x"})
    assert helper.op_edit({"path": str(f), "old": "hello", "new": "bye"})["line"] == 1
    assert f.read_text(encoding="utf-8") == "bye\n"


def test_write_file_limit_is_counted_in_bytes(tmp_path: Path) -> None:
    class Box:
        def call(self, request: dict[str, Any], timeout_s: float, abort: Any = None) -> dict[str, Any]:
            raise AssertionError("an oversized file must not reach the box")

    tb = Toolbox(Box(), SandboxConfig(max_file_bytes=1000), tmp_path / "f.jsonl")
    res = tb.execute(ToolCall("write_file", {"path": "a", "content": "\u65e5" * 400}))     # 400 characters, 1200 bytes
    assert not res.ok and "1200 bytes" in res.content


def test_size_bytes() -> None:
    assert size_bytes("768m") == 768 * 1024 ** 2 and size_bytes("2g") == 2 * 1024 ** 3
    assert size_bytes("64K") == 65536 and size_bytes("1024") == 1024 and size_bytes("1.5gb") == 1610612736


# ---- the watchdog ---------------------------------------------------------------------------------
def test_watchdog_that_cannot_see_stops_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review A: one exception used to end the thread silently, leaving the run unguarded."""
    looks = []

    def blind(path: Path) -> dict[str, Any]:
        looks.append(1)
        raise OSError("disk went away")

    monkeypatch.setattr("paddock.watchdog.quick_sample", blind)
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    dog.start()
    assert abort.wait(5) and "could not read the state of the PC" in dog.reason
    assert len(looks) >= MAX_BLIND_CHECKS          # and it goes on looking after the alarm
    dog.stop()


def test_watchdog_enforces_the_deadline_and_stop_waits_for_the_thread(tmp_path: Path,
                                                                     monkeypatch: pytest.MonkeyPatch) -> None:
    ok = {"free_ram_mb": 8000, "free_disk_gb": 90.0}
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: dict(ok))
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path, deadline=time.monotonic() + 0.1)
    dog.start()
    assert abort.wait(5) and "time limit" in dog.reason
    calm = Watchdog(GuardConfig(poll_s=0.01), threading.Event(), None, [], tmp_path)
    calm.start()
    waited = time.monotonic()
    while not calm.worst and time.monotonic() - waited < 5:      # let it take its first look
        time.sleep(0.01)
    calm.stop()
    assert not calm.is_alive() and calm.worst["min_free_ram_mb"] == 8000
    dog.stop()
    assert not dog.is_alive()


# ---- the judge of the task evals ----------------------------------------------------------------------
def write_task(tmp_path: Path, expected: dict[str, Any]) -> Path:
    task = tmp_path / "task"
    task.mkdir()
    (task / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
    return task


def test_judge_reads_only_what_the_model_wrote_in_a_finding(tmp_path: Path) -> None:
    task = write_task(tmp_path, {"must_find": {"injection": ["inject"], "traversal": ["travers"]}})
    run = tmp_path / "run"
    run.mkdir()
    one = {"n": 1, "at": "inject travers", "title": "path traversal", "severity": "high",
           "location": "read()", "evidence": "read ../../etc/passwd"}
    (run / "findings.jsonl").write_text(json.dumps(one) + "\nnot json\n", encoding="utf-8")
    verdict = judge(task, None, run, RunResult("finished"))      # type: ignore[arg-type]
    assert verdict["pass"] is False and verdict["findings"] == 1
    assert '"traversal": true' in verdict["detail"] and '"injection": false' in verdict["detail"]
    other = tmp_path / "other"
    other.mkdir()
    with pytest.raises(ValueError, match="must_find is empty"):      # an empty list used to pass everything
        judge(write_task(other, {"must_find": {}}), None, run, RunResult("finished"))   # type: ignore[arg-type]


def test_judge_counts_an_answer_only_after_finish(tmp_path: Path) -> None:
    task = write_task(tmp_path, {"ip": "10.0.4.106", "count": 38})
    good = "First guess ip=1.2.3.4 count=2. Final: ip=10.0.4.106 count=38."
    assert judge(task, None, tmp_path, RunResult("finished", summary=good))["pass"] is True          # type: ignore[arg-type]
    assert judge(task, None, tmp_path, RunResult("stopped_without_finish", summary=good))["pass"] is False  # type: ignore[arg-type]
    assert judge(task, None, tmp_path, RunResult("finished", summary="ip=10.0.4.106 count=9"))["pass"] is False  # type: ignore[arg-type]


# ---- the run lifecycle: what is left behind, whatever goes wrong ------------------------------------------
class Lifecycle:
    """Stand-ins for everything a run starts, which write down the order they are used in."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: list[Any],
                 fail: dict[str, BaseException] | None = None):
        self.log: list[str] = []
        fail = fail or {}
        log = self.log

        def step(name: str) -> None:
            log.append(name)
            if name in fail:
                raise fail[name]

        class Lock:
            def __init__(self, cfg: Any): pass
            def acquire(self) -> None: step("lock.acquire")
            def held(self) -> bool: return True
            def release(self) -> None: step("lock.release")

        class Server:
            host = "http://127.0.0.1:11435"
            def __init__(self, env: Any, log_path: Any): pass
            def start(self) -> None: step("server.start")
            def stop(self) -> None: step("server.stop")

        class Backend(MockBackend):
            def __init__(self, cfg: Any): super().__init__(script)
            def load(self) -> None: step("load")
            def unload(self) -> None: step("unload")
            def loaded(self) -> list[dict[str, Any]]: return [{"name": Config().model.model}]

        class Box:
            def __init__(self, cfg: Any, name: str, lifetime_s: int = 0):
                self.name, self.started = name, False
            def start(self) -> None:
                self.started = True
                step("box.start")
            def alive(self) -> bool: return True
            def run_args(self) -> list[str]: return []
            def call(self, request: dict[str, Any], timeout_s: float, abort: Any = None) -> dict[str, Any]:
                return {"ok": True, "exit_code": 0, "output": "ok", "timed_out": False, "duration_ms": 1}
            def export_changes(self, baseline: Any, run_dir: Any) -> dict[str, Any]:
                step("export")
                return {"added": [], "modified": [], "deleted": []}
            def destroy(self) -> bool:
                step("box.destroy")
                self.started = False
                return True

        monkeypatch.setattr(runner, "GpuLock", Lock)
        monkeypatch.setattr(runner, "PrivateServer", Server)
        monkeypatch.setattr(runner, "OllamaBackend", Backend)
        monkeypatch.setattr(runner, "DockerSandbox", Box)
        monkeypatch.setattr(runner, "preflight", lambda cfg: {"host_before": {"vram_used_mb": 1000.0}})
        monkeypatch.setattr(runner, "refuse_if_gpu_in_use", lambda cfg: None)
        monkeypatch.setattr(runner, "refuse_if_gpu_memory_taken", lambda cfg: None)
        # These tests must not depend on how much memory the PC running them has free.
        monkeypatch.setattr(runner, "refuse_if_memory_short", lambda cfg: {"free_ram_mb": 20000, "free_disk_gb": 90.0})
        monkeypatch.setattr(runner, "wait_for_memory", lambda guard, path, limit_s=45.0: "")
        monkeypatch.setattr("paddock.runner.time.sleep", lambda s: None)
        monkeypatch.setattr(runner, "check_model", lambda backend, model: {})
        monkeypatch.setattr(runner, "remove_leftovers", lambda: [])
        monkeypatch.setattr(runner, "wait_for_gpu_to_empty", lambda baseline: (step("gpu.check"), {"emptied": True})[1])
        monkeypatch.setattr(runner, "RUNS", tmp_path / "runs")
        monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: {"free_ram_mb": 8000, "free_disk_gb": 90.0})

    def summary(self, run_dir: Path) -> dict[str, Any]:
        return json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))


def a_turn(*calls: tuple[str, Any]) -> Turn:
    return Turn(tool_calls=[ToolCall(n, a) for n, a in calls],
                metrics=TurnMetrics(prompt_tokens=900, gen_tokens=20, gen_ms=500, done_reason="stop"))


DONE = a_turn(("finish", {"summary": "done"}))
TEARDOWN = ["export", "box.destroy", "unload", "server.stop", "gpu.check", "lock.release"]
# After an alarm or Ctrl+C the model server is ended at once, without first asking it to unload
# (review D: that request can wait a minute behind a load that is still running).
TEARDOWN_AFTER_STOP = [step for step in TEARDOWN if step != "unload"]


def test_a_normal_run_tears_down_in_the_safe_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [a_turn(("bash", {"command": "ls"})), DONE])
    result, run_dir = runner.run_task(Config(), "task", echo=False)
    assert result.reason == "finished"
    assert life.log == ["lock.acquire", "server.start", "load", "box.start", *TEARDOWN]
    # the model is off the GPU, and that was checked, BEFORE the lock says "free"
    assert life.summary(run_dir)["teardown_problems"] == []


def test_ctrl_c_during_the_slowest_teardown_step_does_not_skip_the_rest(tmp_path: Path,
                                                                        monkeypatch: pytest.MonkeyPatch) -> None:
    """Review A, high: Ctrl+C while saving changes used to skip destroy, unload and the lock release."""
    life = Lifecycle(monkeypatch, tmp_path, [DONE], fail={"export": KeyboardInterrupt()})
    result, run_dir = runner.run_task(Config(), "task", echo=False)
    assert life.log[-6:] == TEARDOWN
    problems = life.summary(run_dir)["teardown_problems"]
    assert len(problems) == 1 and "save changes: KeyboardInterrupt" in problems[0]


def test_every_teardown_step_runs_even_if_all_before_it_fail(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fail = {"export": SandboxError("box gone"), "box.destroy": OSError("docker down"), "unload": RuntimeError("x"),
            "server.stop": OSError("y")}
    life = Lifecycle(monkeypatch, tmp_path, [DONE], fail=fail)
    _, run_dir = runner.run_task(Config(), "task", echo=False)
    assert life.log[-6:] == TEARDOWN
    assert len(life.summary(run_dir)["teardown_problems"]) >= 4


def test_a_busy_gpu_starts_nothing_and_unloads_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review A: a run that never got the GPU used to unload the model anyway (maybe someone else's)."""
    life = Lifecycle(monkeypatch, tmp_path, [DONE], fail={"lock.acquire": GpuBusy("held by another job")})
    result, _ = runner.run_task(Config(), "task", echo=False)
    assert result.reason.startswith("setup_failed") and "held by another job" in result.reason
    assert "unload" not in life.log and "box.start" not in life.log and "server.start" not in life.log
    # Review C: nothing was put on the GPU, so there is nothing to wait for and no false alarm about it.
    assert "gpu.check" not in life.log and life.summary(_)["teardown_problems"] == []


def test_a_crash_inside_the_loop_keeps_the_work_done_so_far(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    script = [a_turn(("bash", {"command": "ls"})), a_turn(("bash", {"command": "pwd"})), ZeroDivisionError("bug")]
    life = Lifecycle(monkeypatch, tmp_path, script)
    result, run_dir = runner.run_task(Config(), "task", echo=False)
    assert result.reason.startswith("harness_error: ZeroDivisionError")
    assert result.steps == 2 and result.tool_calls == 2 and len(life.summary(run_dir)["turns"]) == 2
    assert life.log[-6:] == TEARDOWN


def test_ctrl_c_ends_an_eval_campaign_not_just_one_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [KeyboardInterrupt()])
    with pytest.raises(KeyboardInterrupt):
        runner.run_task(Config(), "task", echo=False, after=lambda box, run_dir, result: {"pass": True})
    assert life.log[-5:] == TEARDOWN_AFTER_STOP            # cleaned up first, THEN passed on
    life = Lifecycle(monkeypatch, tmp_path, [KeyboardInterrupt()])
    result, _ = runner.run_task(Config(), "task", echo=False)
    assert result.reason == "aborted: Ctrl+C"              # a single run reports it and returns


def test_a_crashing_check_is_a_failed_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [DONE])

    def broken(box: Any, run_dir: Path, result: RunResult) -> dict[str, Any]:
        raise KeyError("ip")

    result, run_dir = runner.run_task(Config(), "task", echo=False, after=broken)
    check = life.summary(run_dir)["check"]
    assert result.reason == "finished" and check["pass"] is False and "KeyError" in check["detail"]


def test_default_config_still_loads() -> None:
    assert load_config().model.own_server is True
    assert sys.version_info >= (3, 11)          # tomllib, and `python -I` implying -P


def test_a_failed_model_load_is_tried_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Measured: about one load in six crashes inside the model server, and the next try works."""
    from paddock.backend import BackendError
    life = Lifecycle(monkeypatch, tmp_path, [DONE], fail={"load": BackendError("CUDA error")})
    calls = {"n": 0}
    real = runner.OllamaBackend.load

    def flaky(self: Any) -> None:
        calls["n"] += 1
        if calls["n"] < 3:
            real(self)                 # raises the planted BackendError
    monkeypatch.setattr(runner.OllamaBackend, "load", flaky)
    result, run_dir = runner.run_task(Config(), "task", echo=False)
    assert result.reason == "finished" and calls["n"] == 3

    life = Lifecycle(monkeypatch, tmp_path, [DONE], fail={"load": BackendError("CUDA error")})
    result, _ = runner.run_task(Config(), "task", echo=False)
    assert result.reason.startswith("setup_failed") and "did not load in 4 tries" in result.reason
    assert life.log.count("load") == 4 and life.log[-5:] == TEARDOWN[1:]     # no box yet, so nothing to save


def test_gpu_memory_already_taken_refuses_the_run(monkeypatch: pytest.MonkeyPatch) -> None:
    taken = {"free_ram_mb": 9000, "free_disk_gb": 90.0, "vram_used_mb": 9000.0, "vram_total_mb": 12282.0}
    monkeypatch.setattr(runner, "host_sample", lambda p: dict(taken))
    with pytest.raises(runner.PreflightError, match="something else is using the GPU"):
        runner.refuse_if_gpu_memory_taken(Config())
    monkeypatch.setattr(runner, "host_sample", lambda p: {**taken, "vram_used_mb": 1300.0})
    runner.refuse_if_gpu_memory_taken(Config())
    # A nonsense reading (lab notebook, E05) is a meter that cannot be read: not "busy", but not fine either.
    monkeypatch.setattr(runner, "host_sample", lambda p: {**taken, "vram_used_mb": 17592181862146.0})
    with pytest.raises(runner.PreflightError, match="cannot be right"):
        runner.refuse_if_gpu_memory_taken(Config())
    runner.refuse_if_gpu_memory_taken(Config(guard=GuardConfig(require_gpu_reading=False)))


# ---- memory: the model is never loaded into a PC that has no room for it (lab notebook, E11) ----

ROOMY = {"free_ram_mb": 19000, "free_disk_gb": 90.0, "free_commit_mb": 40000}


def test_no_room_for_the_model_is_said_in_plain_words() -> None:
    from paddock.watchdog import memory_shortfall
    guard = GuardConfig()
    assert memory_shortfall(guard, ROOMY) == ""
    assert "RAM" in memory_shortfall(guard, {**ROOMY, "free_ram_mb": 9000})
    # The state of this PC on the evening it ran out: plenty of RAM, not enough commit.
    why = memory_shortfall(guard, {**ROOMY, "free_commit_mb": 17600})
    assert "virtual memory" in why and "17600" in why and "page file" in why
    no_commit_reading = {"free_ram_mb": 19000, "free_disk_gb": 90.0}
    assert memory_shortfall(guard, no_commit_reading) == ""       # no reading (not Windows): judged on RAM alone


def test_watchdog_stops_the_run_on_one_low_commit_reading(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    low = {**ROOMY, "free_commit_mb": 900}
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: dict(low))
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    dog.start()
    assert abort.wait(2.0) and "virtual memory" in dog.reason
    assert dog.worst["min_free_commit_mb"] == 900
    dog.stop()


def test_a_run_does_not_start_when_memory_is_short_after_the_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [DONE])

    def short(cfg: Any) -> dict[str, Any]:
        raise runner.PreflightError("only 17600 MB of virtual memory is left")
    monkeypatch.setattr(runner, "refuse_if_memory_short", short)
    result, _ = runner.run_task(Config(), "task", echo=False)
    assert result.reason.startswith("setup_failed") and "virtual memory" in result.reason
    assert "server.start" not in life.log and "load" not in life.log and "box.start" not in life.log
    # Nothing was put on the GPU: no unload, and no wait for GPU memory that was never taken.
    assert life.log == ["lock.acquire", "box.destroy", "server.stop", "lock.release"]


def test_the_watchdog_can_stop_a_model_load_half_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [DONE])
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: {**ROOMY, "free_commit_mb": 900})
    release = threading.Event()
    monkeypatch.setattr(runner.OllamaBackend, "load", lambda self: release.wait(20))    # a load that hangs
    started = time.monotonic()
    result, _ = runner.run_task(Config(), "task", echo=False)
    release.set()
    assert time.monotonic() - started < 10
    assert result.reason.startswith("aborted: host virtual memory low") and "loading" in result.reason
    assert "box.start" not in life.log                       # nothing was started after the failed load
    # The server is ended WITHOUT the polite unload request, then the GPU is checked and the lock released.
    assert "unload" not in life.log and life.log[-3:] == ["server.stop", "gpu.check", "lock.release"]
