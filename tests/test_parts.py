"""Tool gate, config, transcript, watchdog rules, sandbox flags. No GPU, no Docker."""
from __future__ import annotations

import io
import json
import tarfile
import threading
from pathlib import Path
from typing import Any

import pytest

from paddock.backend import OllamaBackend, ToolCall
from paddock.config import Config, GuardConfig, ModelConfig, SandboxConfig, load_config
from paddock.gpulock import to_wsl_path
from paddock.sandbox import RUN_LABEL, DockerSandbox, _clean
from paddock.tools import Toolbox, tool_specs, validate
from paddock.transcript import Transcript, TranscriptFull, read_events, render, safe_text
from paddock.watchdog import Watchdog


class RecordingBox:
    def __init__(self, answer: dict[str, Any]):
        self.answer, self.requests = answer, []

    def call(self, request: dict[str, Any], timeout_s: float, abort: Any = None) -> dict[str, Any]:
        self.requests.append((request, timeout_s))
        return self.answer


BASH_SCHEMA = tool_specs(SandboxConfig())[0]["function"]["parameters"]


# ---- the tool gate ----------------------------------------------------------------
@pytest.mark.parametrize("args, problem", [
    ({"command": "ls", "evil": 1}, "unknown argument"),
    ({}, "missing required"),
    ({"command": 5}, "must be a string"),
    ({"command": "x" * 20001}, "too long"),
    ({"command": "ls", "timeout_s": 0}, "at least"),
    ({"command": "ls", "timeout_s": 99999}, "at most"),
    ({"command": "ls", "timeout_s": True}, "whole number"),
    ({"command": "ls", "timeout_s": "--5"}, "whole number"),      # these two used to crash the run
    ({"command": "ls", "timeout_s": "\u00b2"}, "whole number"),
    ({"command": "ls", "timeout_s": "9" * 5000}, "whole number"),
    ({"command": "ls", "timeout_s": float("nan")}, "whole number"),
    ("not json", "not valid JSON"),
    ([1, 2], "must be a JSON object"),
])
def test_validate_rejects(args: Any, problem: str) -> None:
    clean, why = validate(BASH_SCHEMA, args)
    assert clean is None and problem in (why or "")


def test_validate_accepts_and_coerces() -> None:
    assert validate(BASH_SCHEMA, {"command": "ls", "timeout_s": "30"}) == ({"command": "ls", "timeout_s": 30}, None)
    assert validate(BASH_SCHEMA, '{"command": "ls"}') == ({"command": "ls"}, None)
    assert validate(BASH_SCHEMA, {"command": "ls", "timeout_s": None}) == ({"command": "ls"}, None)


def test_bash_goes_to_the_box_as_data(tmp_path: Path) -> None:
    box = RecordingBox({"ok": True, "exit_code": 2, "output": "nope\n", "timed_out": False, "duration_ms": 1500})
    tb = Toolbox(box, SandboxConfig(), tmp_path / "f.jsonl")
    res = tb.execute(ToolCall("bash", {"command": "rm -rf / ; $(reboot)", "timeout_s": 7}))
    request, timeout = box.requests[0]
    assert request == {"op": "bash", "cmd": "rm -rf / ; $(reboot)", "timeout_s": 7, "max_output": 12000}
    assert timeout == 7
    assert res.ok is False and res.content == "exit code 2 (1.5s)\nnope\n" and res.meta["exit_code"] == 2


def test_bash_timeout_and_box_error_are_reported(tmp_path: Path) -> None:
    tb = Toolbox(RecordingBox({"ok": True, "exit_code": None, "output": "", "timed_out": True}),
                 SandboxConfig(), tmp_path / "f.jsonl")
    assert "TIMED OUT after 120s" in tb.execute(ToolCall("bash", {"command": "sleep 999"})).content
    tb = Toolbox(RecordingBox({"ok": False, "error": "boom"}), SandboxConfig(), tmp_path / "f.jsonl")
    res = tb.execute(ToolCall("bash", {"command": "ls"}))
    assert res.content == "error: boom" and "exit_code" not in res.meta


def test_oversized_box_answer_is_clipped(tmp_path: Path) -> None:
    tb = Toolbox(RecordingBox({"ok": True, "exit_code": 0, "output": "z" * 10_000_000}),
                 SandboxConfig(), tmp_path / "f.jsonl")
    assert len(tb.execute(ToolCall("bash", {"command": "x"})).content) < 13_000


def test_findings_are_written_as_escaped_data(tmp_path: Path) -> None:
    tb = Toolbox(RecordingBox({}), SandboxConfig(), tmp_path / "f.jsonl")
    res = tb.execute(ToolCall("report_finding", {
        "title": "path traversal\x1b[2J", "severity": "high", "location": "app.py:10",
        "evidence": "line1\nline2 \u202e rtl"}))
    assert res.ok and tb.findings == 1
    raw = (tmp_path / "f.jsonl").read_text(encoding="utf-8")
    assert raw.count("\n") == 1 and "\x1b" not in raw and "\u202e" not in raw
    assert json.loads(raw)["title"] == "path traversal\x1b[2J"
    bad = tb.execute(ToolCall("report_finding", {"title": "t", "severity": "apocalyptic",
                                                 "location": "x", "evidence": "y"}))
    assert not bad.ok and "must be one of" in bad.content


def test_finish_needs_a_summary(tmp_path: Path) -> None:
    tb = Toolbox(RecordingBox({}), SandboxConfig(), tmp_path / "f.jsonl")
    assert not tb.execute(ToolCall("finish", {})).finished
    done = tb.execute(ToolCall("finish", {"summary": "ok"}))
    assert done.finished and done.summary == "ok"


def test_tool_specs_are_stable() -> None:
    a, b = json.dumps(tool_specs(SandboxConfig())), json.dumps(tool_specs(SandboxConfig()))
    assert a == b
    assert [s["function"]["name"] for s in tool_specs(SandboxConfig())] == [
        "bash", "read_file", "write_file", "edit_file", "report_finding", "finish"]


# ---- config ---------------------------------------------------------------------------
def test_config_overrides_merge_and_typos_fail(tmp_path: Path) -> None:
    f = tmp_path / "c.toml"
    f.write_text('[model]\nthink = "low"\n[model.options]\nnum_ctx = 32768\n[sandbox]\nmemory = "1g"\n',
                 encoding="utf-8")
    cfg = load_config(f)
    assert cfg.model.think == "low" and cfg.model.options["num_ctx"] == 32768
    assert cfg.model.options["top_k"] == 20 and cfg.sandbox.memory == "1g"
    with pytest.raises(ValueError, match="unknown setting"):
        load_config(overrides={"sandbox": {"memroy": "64g"}})
    with pytest.raises(ValueError, match="unknown config section"):
        load_config(overrides={"sandbx": {}})
    with pytest.raises(Exception):
        cfg.sandbox.memory = "64g"   # type: ignore[misc]  frozen


def test_backend_refuses_a_remote_host() -> None:
    with pytest.raises(ValueError, match="must be local"):
        OllamaBackend(ModelConfig(host="http://example.com:11434"))
    OllamaBackend(ModelConfig(host="http://localhost:11434"))


# ---- sandbox flags and the export reader ---------------------------------------------------
def test_run_args_carry_every_lock() -> None:
    args = DockerSandbox(SandboxConfig(), "x").run_args()
    line = " ".join(args)
    for needed in ["--network none", "--cap-drop ALL", "--security-opt no-new-privileges", "--user 1000:1000",
                   "--read-only", "--pids-limit 256", "--memory 2g", "--memory-swap 2g", "--cpus 4.0", "--init"]:
        assert needed in line, needed
    for forbidden in ["--privileged", "-v", "--volume", "--mount", "--gpus", "docker.sock", "--cap-add",
                      "--network host", "--pid", "--device"]:
        assert forbidden not in args and forbidden not in line.replace("--pids-limit", ""), forbidden
    assert sum(a == "--tmpfs" for a in args) == 3
    assert "--pull never" in line and "--label " + RUN_LABEL in line
    for mount in [a for a in args if a.startswith(("/work:", "/tmp:", "/home/agent:"))]:
        assert "nosuid" in mount and "nodev" in mount and "size=" in mount, mount
    assert args[-2:] == ["sleep", "7200"]          # the box ends by itself; never `sleep infinity`


@pytest.mark.parametrize("name, expected", [
    ("./pkg/app.py", "pkg/app.py"), ("../evil", None), ("a/../../b", None), ("./.git/config", None),
    ("x\x1b[2J.txt", None), ("a/__pycache__/b.pyc", None), ("C:\\Windows\\x", "C:/Windows/x"), (".", None),
])
def test_export_names_are_cleaned(name: str, expected: str | None) -> None:
    assert _clean(name) == expected


# ---- transcript -------------------------------------------------------------------------------
def test_transcript_budget_and_replay(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    log = Transcript(path, 600)
    log.event("turn", step=1, metrics={"prompt_tokens": 10, "cached_tokens": 4, "gen_tokens": 5,
                                       "gen_tps": 30.0, "ttft_ms": 1200}, thinking="hm", content="\x1b[31mred")
    with pytest.raises(TranscriptFull):
        log.event("tool", name="bash", arguments={"command": "x" * 900}, ok=True, result="y")
    log.event("run_end", reason="transcript_full")     # the last word always gets written
    log.close()
    events = read_events(path)
    assert [e["kind"] for e in events] == ["turn", "run_end"]
    text = render(path)
    assert "\x1b" not in text and "\\x1b[31mred" in text and "4 cached" in text


def test_safe_text_strips_control_characters() -> None:
    assert safe_text("a\x07b\x1b]0;title\x07c\r\n") == "a\\x07b\\x1b]0;title\\x07c\\x0d\n"
    assert safe_text("safe \u202e reversed \u200b hidden") == "safe \\u202e reversed \\u200b hidden"
    assert safe_text("caf\u00e9 \u65e5\u672c") == "caf\u00e9 \u65e5\u672c"      # ordinary non-English text is left alone
    assert len(safe_text("x" * 10_000, 200)) < 300


# ---- watchdog rules -----------------------------------------------------------------------------
def dog(tmp_path: Path, **cfg: Any) -> Watchdog:
    return Watchdog(GuardConfig(**cfg), threading.Event(), None, [tmp_path / "STOP"], tmp_path)


OK = {"free_ram_mb": 8000, "free_disk_gb": 90.0, "gpu_temp_c": 60.0}


def test_watchdog_rules(tmp_path: Path) -> None:
    d = dog(tmp_path)
    assert d.check(OK) == ""
    assert d.check({**OK, "free_ram_mb": 500}) == ""            # one low reading is tolerated
    assert "RAM low" in d.check({**OK, "free_ram_mb": 500})     # two in a row is not
    assert "disk low" in dog(tmp_path).check({**OK, "free_disk_gb": 3.0})
    assert "too hot" in dog(tmp_path).check({**OK, "gpu_temp_c": 91.0})
    assert dog(tmp_path).check({"free_ram_mb": 8000, "free_disk_gb": 90.0}) == ""   # no GPU readings
    (tmp_path / "STOP").write_text("", encoding="utf-8")
    assert "STOP file" in dog(tmp_path).check(OK)


def test_watchdog_notices_a_lost_gpu_lock(tmp_path: Path) -> None:
    d = Watchdog(GuardConfig(), threading.Event(), None, [], tmp_path, lock_held=lambda: False)
    assert "GPU lock" in d.check(OK)


def test_watchdog_thread_sets_abort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("paddock.watchdog.quick_sample", lambda p: {**OK, "free_disk_gb": 1.0})
    abort = threading.Event()
    d = Watchdog(GuardConfig(poll_s=0.01), abort, None, [], tmp_path)
    d.start()
    assert abort.wait(2) and "disk low" in d.reason


def test_wsl_path_mapping() -> None:
    assert to_wsl_path(Path("C:/Users/Owner/projects/paddock/x.sh")) == "/mnt/c/Users/Owner/projects/paddock/x.sh"


def test_defaults_are_the_safe_ones() -> None:
    cfg = Config()
    assert cfg.guard.use_gpu_lock and cfg.guard.refuse_if_other_model_loaded
    assert cfg.model.host.startswith("http://127.0.0.1")
    assert not hasattr(cfg.sandbox, "network")     # there is no setting that turns the network on
