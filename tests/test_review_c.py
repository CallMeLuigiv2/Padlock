"""Tests for what the third review (docs/reviews/review-C-docs-and-guards.md) found.

Each test names the finding it pins down. The review was done by a different
model than the one that wrote the code, working from the code alone.
"""
from __future__ import annotations

import io
import json
import tarfile
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from paddock import evals, runner
from paddock.bench import load_trials
from paddock.config import Config, GuardConfig, load_config
from paddock.loop import RunResult
from paddock.sandbox import write_patch
from paddock.watchdog import MAX_BLIND_CHECKS, Watchdog

from test_review import DONE, Lifecycle, load_module

ROOMY = {"free_ram_mb": 19000, "free_disk_gb": 90.0, "free_commit_mb": 40000}


def wait_until(condition: Any, limit_s: float = 5.0) -> bool:
    started = time.monotonic()
    while time.monotonic() - started < limit_s:
        if condition():
            return True
        time.sleep(0.01)
    return False


# ---- the watchdog -------------------------------------------------------------------------------------
def test_watchdog_goes_on_watching_after_its_first_alarm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 3: the thread used to end at the first alarm, so the tear-down ran with nobody watching."""
    state = {**ROOMY, "free_disk_gb": 1.0}
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: dict(state))
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    dog.start()
    assert abort.wait(2) and "disk low" in dog.reason
    state.update(free_disk_gb=90.0, free_commit_mb=700)            # a second, different problem, later
    assert wait_until(lambda: dog.later), "the watchdog stopped looking after its first alarm"
    assert dog.is_alive() and "virtual memory" in dog.later[0]
    assert "disk low" in dog.reason                                 # the reason for the abort is the FIRST alarm
    assert dog.worst["min_free_commit_mb"] == 700                   # and the record covers what came after
    dog.stop()
    assert not dog.is_alive()


def test_a_slow_gpu_reading_does_not_delay_the_memory_alarm(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 11: nvidia-smi can take seconds while a model loads, which is when memory moves fastest."""
    release = threading.Event()
    monkeypatch.setattr("paddock.watchdog.gpu_sample", lambda: release.wait(20) and None)
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: {**ROOMY, "free_commit_mb": 900})
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    started = time.monotonic()
    dog.start()
    assert abort.wait(2) and "virtual memory" in dog.reason
    assert time.monotonic() - started < 2
    release.set()
    dog.stop()


def test_watchdog_that_cannot_read_the_gpu_says_so(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Docs finding 5: a failing nvidia-smi was swallowed, so "GPU too hot" could never fire."""
    monkeypatch.setattr("paddock.watchdog.GPU_POLL_S", 0.01)
    monkeypatch.setattr("paddock.watchdog.gpu_sample", lambda: None)
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: dict(ROOMY))
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    dog.start()
    assert abort.wait(5) and "could not read the GPU" in dog.reason
    assert dog._gpu_misses >= MAX_BLIND_CHECKS
    dog.stop()
    # Someone without that tool can say so, and then the missing reading is not an alarm.
    calm_abort = threading.Event()
    calm = Watchdog(GuardConfig(poll_s=0.01, require_gpu_reading=False), calm_abort, None, [], tmp_path)
    calm.start()
    assert wait_until(lambda: calm._gpu_misses >= MAX_BLIND_CHECKS + 2)
    assert not calm_abort.is_set()
    calm.stop()


def test_a_run_is_refused_when_the_gpu_cannot_be_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runner, "host_sample", lambda p: dict(ROOMY))          # no GPU keys at all
    with pytest.raises(runner.PreflightError, match="nvidia-smi gave no reading"):
        runner.refuse_if_gpu_memory_taken(Config())
    relaxed = Config(guard=GuardConfig(require_gpu_reading=False))
    runner.refuse_if_gpu_memory_taken(relaxed)


# ---- the end of a run ---------------------------------------------------------------------------------
def test_no_gpu_reading_is_not_reported_as_an_empty_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    """Finding 7: with no reading the check used to say `emptied: True` without having seen anything."""
    monkeypatch.setattr(runner, "host_sample", lambda p: dict(ROOMY))
    assert runner.wait_for_gpu_to_empty(900.0, limit_s=0.1)["emptied"] is None
    assert runner.wait_for_gpu_to_empty(None, limit_s=0.1)["emptied"] is None
    monkeypatch.setattr(runner, "host_sample", lambda p: {**ROOMY, "vram_used_mb": 1100.0})
    assert runner.wait_for_gpu_to_empty(900.0, limit_s=0.1)["emptied"] is True
    monkeypatch.setattr(runner, "host_sample", lambda p: {**ROOMY, "vram_used_mb": 11000.0})
    monkeypatch.setattr("paddock.runner.time.sleep", lambda s: None)
    assert runner.wait_for_gpu_to_empty(900.0, limit_s=0.05)["emptied"] is False


def test_an_unseen_gpu_is_a_teardown_problem(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [DONE])
    monkeypatch.setattr(runner, "wait_for_gpu_to_empty", lambda baseline: {"emptied": None})
    _, run_dir = runner.run_task(Config(), "task", echo=False)
    problems = life.summary(run_dir)["teardown_problems"]
    assert len(problems) == 1 and "could not see whether the GPU memory came back" in problems[0]
    assert life.log[-1] == "lock.release"                # the lock is still given back


def test_a_stop_during_setup_is_obeyed_before_the_next_step(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Smaller finding: the STOP file was not looked at between the slow set-up steps."""
    life = Lifecycle(monkeypatch, tmp_path, [DONE])
    (tmp_path / "runs").mkdir(exist_ok=True)
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    (tmp_path / "STOP").write_text("", encoding="utf-8")
    real_start = runner.PrivateServer.start

    def slow_start(self: Any) -> None:
        real_start(self)
        # Long enough for the watchdog to find the file. (Not time.sleep: the fixture switches that off.)
        threading.Event().wait(0.8)
    monkeypatch.setattr(runner.PrivateServer, "start", slow_start)
    result, _ = runner.run_task(Config(), "task", echo=False)
    assert result.reason.startswith("aborted: STOP file found") and "model server was starting" in result.reason
    assert "load" not in life.log and "box.start" not in life.log
    assert life.log[-2:] == ["gpu.check", "lock.release"]     # a server was started, so the GPU is checked


# ---- settings -----------------------------------------------------------------------------------------
def test_a_misspelt_model_option_is_an_error(tmp_path: Path) -> None:
    """Docs finding 4: Ollama ignores an option it does not know, so a typo looked like "no effect"."""
    path = tmp_path / "c.toml"
    path.write_text("[model.options]\ndraft_num_predcit = 2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="draft_num_predcit"):
        load_config(path)
    path.write_text('[model.server_env]\nPATH = "x"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="PATH"):
        load_config(path)
    path.write_text('[model.options]\ndraft_num_predict = 2\n[model.server_env]\nLLAMA_ARG_CACHE_RAM = "0"\n',
                    encoding="utf-8")
    cfg = load_config(path)
    assert cfg.model.options["draft_num_predict"] == 2 and cfg.model.server_env == {"LLAMA_ARG_CACHE_RAM": "0"}


def test_every_shipped_config_file_still_loads() -> None:
    for path in sorted((Path(__file__).resolve().parent.parent / "configs").glob("*.toml")):
        load_config(path)


# ---- getting the changes out ----------------------------------------------------------------------------
def test_an_export_that_did_not_see_every_file_is_not_called_complete(tmp_path: Path) -> None:
    """Finding 4: a walk cut short left a changed file out, and the report called it deleted and complete."""
    exporter = load_module("exporter")
    work = tmp_path / "work"
    (work / "zz").mkdir(parents=True)
    for i in range(12):
        (work / f"junk{i:02}.txt").write_text("x", encoding="utf-8")
    (work / "zz" / "app.py").write_text("changed\n", encoding="utf-8")
    exporter.MAX_WALK = 10
    out = io.BytesIO()
    report = exporter.export(str(work), {"first": ["zz/app.py"], "max_file": 1000, "max_total": 100_000,
                                         "max_files": 100}, out)
    assert report["walk_cut"] is True
    exporter.MAX_WALK = 2_000_000
    whole = exporter.export(str(work), {"first": [], "max_file": 1000, "max_total": 100_000, "max_files": 100},
                            io.BytesIO())
    assert whole["walk_cut"] is False and whole["seen"] == 13

    baseline = tmp_path / "baseline.tar"
    with tarfile.open(baseline, "w") as tar:
        data = b"original\n"
        info = tarfile.TarInfo("zz/app.py")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    ws = tmp_path / "workspace.tar"
    ws.write_bytes(out.getvalue())
    changes = write_patch(baseline, ws, tmp_path / "changes.patch", {**report, "cut": False, "no_report": False})
    assert changes["complete"] is False
    assert any("cut short" in note for note in changes["notes"])


# ---- benchmarks ---------------------------------------------------------------------------------------
def test_rows_of_a_block_that_was_given_up_are_not_counted(tmp_path: Path) -> None:
    """Smaller finding: after the last failed try, half a block stayed in the table beside whole ones."""
    def trial(block: int, n: int) -> dict[str, Any]:
        return {"kind": "trial", "arm": "a", "block": block, "trial": n, "warmup": n < 0}
    rows = [{"kind": "header", "spec": {}}, trial(0, -1), trial(0, 0), trial(0, 1),
            trial(1, -1), trial(1, 0),
            {"kind": "arm_failed", "arm": "a", "block": 1, "error": "x", "will_retry": False}]
    path = tmp_path / "r.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    _, trials, failed = load_trials(path)
    assert {t["block"] for t in trials} == {0} and len(failed) == 1


# ---- the task evals -----------------------------------------------------------------------------------
def campaign(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, reasons: list[str]) -> tuple[int, dict[str, Any]]:
    """Run the eval campaign with run_task replaced: attempt i ends with reasons[i] and a passing check."""
    tasks = tmp_path / "tasks"
    for name in ("t1", "t2", "t3"):
        (tasks / name / "project").mkdir(parents=True)
        (tasks / name / "task.txt").write_text("do it", encoding="utf-8")
    monkeypatch.setattr(evals, "TASKS", tasks)
    monkeypatch.setattr(evals, "RESULTS", tmp_path / "results")
    calls = iter(reasons)

    def fake_run(cfg: Any, task: str, project: Path, label: str, echo: bool, after: Any) -> tuple[RunResult, Path]:
        reason = next(calls)
        run_dir = tmp_path / f"run-{label}-{time.monotonic_ns()}"
        run_dir.mkdir()
        check = {"pass": True, "detail": "ok \x1b]0;title\x07"} if reason == "finished" else None
        (run_dir / "summary.json").write_text(json.dumps({"check": check, "turns": []}), encoding="utf-8")
        return RunResult(reason=reason), run_dir
    monkeypatch.setattr(evals, "run_task", fake_run)
    code = evals.run_evals(Config(), "t")
    saved = json.loads(next((tmp_path / "results").glob("*.json")).read_text(encoding="utf-8"))
    return code, saved


def test_a_model_server_failure_is_not_scored_as_a_failed_task(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    """Finding 8: the gate that decides on the fast settings must not count the PC's failures against a setting."""
    code, saved = campaign(monkeypatch, tmp_path, ["finished", "backend_error", "finished"])
    assert [r["void"] for r in saved["rows"]] == [False, True, False]
    assert [r["pass"] for r in saved["rows"]] == [True, False, True]
    printed = capsys.readouterr().out
    assert "2 of 2 passed (1 more attempt(s) not scored" in printed
    assert code == 1                                   # not a clean pass either: an attempt is missing
    assert "\x1b" not in printed and "\x07" not in printed          # finding 9: check output is cleaned first


def test_a_watchdog_stop_ends_the_campaign_without_scoring_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    reason = "aborted: host virtual memory low: 900 MB left (while the model was loading)"
    code, saved = campaign(monkeypatch, tmp_path, ["finished", reason, "finished"])
    assert code == 2 and len(saved["rows"]) == 1 and saved["complete"] is False
    assert "not scored" in capsys.readouterr().out


def test_the_campaign_waits_for_memory_between_attempts_and_not_before_the_first(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """2026-12-10: the third attempt of a campaign was refused for memory the second had not yet handed back."""
    waits: list[float] = []
    monkeypatch.setattr(evals, "wait_for_memory", lambda guard, path, limit_s=45.0: (waits.append(limit_s), "")[1])
    code, saved = campaign(monkeypatch, tmp_path, ["finished", "finished", "finished"])
    assert code == 0 and len(saved["rows"]) == 3
    assert waits == [evals.BETWEEN_ATTEMPTS_S] * 2


# ---- what the fourth review (docs/reviews/review-D-fixes.md) found ---------------------------------------
def fake_docker(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, body: str) -> None:
    """Make every `docker ...` that paddock.sandbox starts run this Python code instead."""
    import subprocess
    import sys
    script = tmp_path / "stand_in.py"
    script.write_text(body, encoding="utf-8")
    real = subprocess.Popen

    def popen(args: Any, **kwargs: Any) -> Any:
        return real([sys.executable, "-I", str(script)], **kwargs)
    monkeypatch.setattr("paddock.sandbox.subprocess.Popen", popen)


def test_a_silent_box_cannot_hold_the_export_past_its_time_limit(tmp_path: Path,
                                                                 monkeypatch: pytest.MonkeyPatch) -> None:
    """Review D, finding 1: the clock was only looked at between two reads, and a silent box never ends a read."""
    from paddock.config import SandboxConfig
    from paddock.sandbox import DockerSandbox, SandboxError
    fake_docker(monkeypatch, tmp_path, "import time\ntime.sleep(30)\n")
    box = DockerSandbox(SandboxConfig(), "paddock-test")
    started = time.monotonic()
    with pytest.raises(SandboxError):                     # nothing came out at all: that is an error
        box.export_tar(tmp_path / "ws.tar", [], timeout_s=1.0)
    assert time.monotonic() - started < 10                # and not 30 s, the lifetime of the silent stand-in


def test_an_export_that_ran_out_of_time_keeps_what_arrived(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review D, finding 1, second half: a cut copy used to be deleted, so the run lost its whole change report."""
    from paddock.config import SandboxConfig
    from paddock.sandbox import DockerSandbox
    fake_docker(monkeypatch, tmp_path,
                "import sys, time\n"
                "while True:\n"
                "    sys.stdout.buffer.write(b'x' * 65536)\n"
                "    sys.stdout.buffer.flush()\n"
                "    time.sleep(0.2)\n")
    box = DockerSandbox(SandboxConfig(), "paddock-test")
    started = time.monotonic()
    report = box.export_tar(tmp_path / "ws.tar", [], timeout_s=1.5)
    assert time.monotonic() - started < 10
    assert report["cut"] is True and report["no_report"] is True
    assert (tmp_path / "ws.tar").stat().st_size >= 65536  # kept, to be read as an incomplete copy
    # ... and the change report built from it says so. This stand-in sent bytes that are
    # not even an archive, the hardest case: the report must still be written, marked incomplete.
    changes = write_patch(None, tmp_path / "ws.tar", tmp_path / "changes.patch", report)
    assert changes["complete"] is False and "could not be read as an archive" in changes["notes"][0]
    assert (tmp_path / "changes.patch").read_text(encoding="utf-8").startswith("# the copy of the workspace")


def test_the_gpu_is_compared_with_the_reading_taken_under_the_lock(tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """Review D: this fix had no test. The reading from before the lock can include the other agent's job."""
    life = Lifecycle(monkeypatch, tmp_path, [DONE])
    monkeypatch.setattr(runner, "refuse_if_memory_short",
                        lambda cfg: {"free_ram_mb": 20000, "free_disk_gb": 90.0, "vram_used_mb": 2222.0})
    seen: list[Any] = []
    monkeypatch.setattr(runner, "wait_for_gpu_to_empty", lambda baseline: (seen.append(baseline), {"emptied": True})[1])
    runner.run_task(Config(), "task", echo=False)
    assert seen == [2222.0]                                # not the 1000.0 that preflight read before the lock
    assert life.log[-1] == "lock.release"


def test_a_leftover_stop_file_is_named_before_anything_starts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review D, finding 6: a STOP file left in the project folder ended every later run with no hint why."""
    monkeypatch.setattr(runner, "ROOT", tmp_path)
    runner.refuse_if_stop_file_is_left()
    (tmp_path / "STOP").write_text("", encoding="utf-8")
    with pytest.raises(runner.PreflightError, match="Delete it"):
        runner.refuse_if_stop_file_is_left()


def test_a_meter_that_says_nonsense_counts_as_a_meter_that_cannot_be_read(tmp_path: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    """Review D, finding 13, and lab notebook E05: nvidia-smi once reported 17,592,181,862,148 MiB in use."""
    monkeypatch.setattr("paddock.watchdog.GPU_POLL_S", 0.01)
    monkeypatch.setattr("paddock.watchdog.gpu_sample", lambda: {"vram_used_mb": 17592181862148.0,
                                                                "vram_total_mb": 12282.0, "gpu_temp_c": 50.0})
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: dict(ROOMY))
    abort = threading.Event()
    dog = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    dog.start()
    assert abort.wait(5) and "could not read the GPU" in dog.reason
    dog.stop()


def test_a_shorter_poll_interval_takes_effect_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review D, finding 5: the benchmark shortens the interval before each load; it used to apply 2 s late."""
    looks: list[float] = []
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: (looks.append(time.monotonic()), dict(ROOMY))[1])
    dog = Watchdog(GuardConfig(poll_s=30.0), threading.Event(), None, [], tmp_path)
    dog.start()
    assert wait_until(lambda: len(looks) == 1)
    dog.poll_s = 0.01
    assert wait_until(lambda: len(looks) >= 3, 3.0), "the new interval was not picked up within 3 s"
    dog.stop()


# ---- running without the shared GPU lock (the owner's note of 2026-12-09) -------------------------------
def test_the_lock_can_be_switched_off_for_every_entry_point(tmp_path: Path) -> None:
    """The two scripts in bench/ used to ignore the setting: they always took the lock, and so always started WSL."""
    from paddock.config import config_path_from, load_config
    assert config_path_from(["--box-only"]) is None
    assert config_path_from(["--config", "configs/no-lock.toml"]) == Path("configs/no-lock.toml")
    with pytest.raises(ValueError, match="needs the path"):
        config_path_from(["--config"])
    root = Path(__file__).resolve().parent.parent
    cfg = load_config(root / "configs" / "no-lock.toml")
    assert cfg.guard.use_gpu_lock is False and load_config().guard.use_gpu_lock is True
    for script in ("neartie.py", "hardkill.py"):
        text = (root / "bench" / script).read_text(encoding="utf-8")
        assert "config_path_from(sys.argv[1:])" in text and "use_gpu_lock" in text, script
