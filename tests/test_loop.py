"""The agent loop, tested with a scripted model and a fake box. No GPU, no Docker."""
from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from paddock.backend import Aborted, BackendError, MockBackend, ToolCall, Turn, TurnMetrics
from paddock.config import Config, load_config
from paddock.loop import AgentLoop, compact, message_chars, protected_count, system_prompt
from paddock.sandbox import SandboxError
from paddock.tools import Toolbox
from paddock.transcript import Transcript, read_events


class FakeBox:
    """Answers every request with a canned result and remembers what it was asked."""

    def __init__(self, answers: dict[str, dict[str, Any]] | None = None, explode_on: str | None = None,
                 on_call: Any = None):
        self.requests: list[dict[str, Any]] = []
        self.answers = answers or {}
        self.explode_on = explode_on
        self.on_call = on_call

    def call(self, request: dict[str, Any], timeout_s: float,
             abort: threading.Event | None = None) -> dict[str, Any]:
        self.requests.append(request)
        if self.on_call:
            self.on_call(request)
        if self.explode_on == request["op"]:
            raise SandboxError("the sandbox is gone")
        default = {"ok": True, "exit_code": 0, "output": "ok\n", "timed_out": False, "duration_ms": 5,
                   "total_bytes": 3, "omitted_bytes": 0, "path": "/work/x", "bytes": 1, "created": True,
                   "line": 1, "text": "     1\thello", "total_lines": 1, "first_line": 1, "last_line": 1}
        return self.answers.get(request["op"], default)


def turn(*calls: tuple[str, Any], content: str = "", done: str = "stop", prompt: int = 1000, gen: int = 50) -> Turn:
    return Turn(content=content, thinking="thinking about it",
                tool_calls=[ToolCall(n, a) for n, a in calls],
                metrics=TurnMetrics(prompt_tokens=prompt, gen_tokens=gen, gen_ms=1000, done_reason=done))


def bash(cmd: str) -> tuple[str, Any]:
    return ("bash", {"command": cmd})


FINISH = ("finish", {"summary": "all done"})


def make(tmp_path: Path, script: list[Any], box: FakeBox | None = None, cfg: Config | None = None,
         abort: threading.Event | None = None) -> tuple[AgentLoop, MockBackend, FakeBox, Path]:
    cfg = cfg or Config()
    box = box or FakeBox()
    backend = MockBackend(script)
    log_path = tmp_path / "t.jsonl"
    toolbox = Toolbox(box, cfg.sandbox, tmp_path / "findings.jsonl", num_ctx=cfg.model.options["num_ctx"])
    loop = AgentLoop(backend, toolbox, cfg,
                     Transcript(log_path, 10_000_000), abort)
    return loop, backend, box, log_path


def test_runs_tools_then_finishes(tmp_path: Path) -> None:
    loop, backend, box, log_path = make(tmp_path, [turn(bash("ls")), turn(bash("pytest -q")), turn(FINISH)])
    result = loop.run("fix it")
    assert result.reason == "finished" and result.summary == "all done"
    assert result.steps == 3 and result.tool_calls == 3 and result.gen_tokens == 150
    assert [r["cmd"] for r in box.requests] == ["ls", "pytest -q"]
    kinds = [e["kind"] for e in read_events(log_path)]
    assert kinds == ["turn", "tool", "turn", "tool", "turn", "tool", "run_end"]


def test_history_only_grows_at_the_end(tmp_path: Path) -> None:
    """The speed property: each request must start with the previous request, unchanged."""
    loop, backend, _, _ = make(tmp_path, [turn(bash("a")), turn(bash("b")), turn(bash("c")), turn(FINISH)])
    loop.run("task")
    for earlier, later in zip(backend.requests, backend.requests[1:]):
        assert later[: len(earlier)] == earlier
        assert len(later) > len(earlier)
    assert backend.requests[0][0]["role"] == "system"
    assert backend.requests[1][2]["thinking"] == "thinking about it"   # reasoning is sent back
    assert backend.requests[1][3] == {"role": "tool", "tool_name": "bash", "content": "exit code 0 (0.0s)\nok\n"}


def test_system_prompt_is_identical_between_runs() -> None:
    assert system_prompt(Config()) == system_prompt(Config())


def test_stops_at_max_steps(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_steps": 3}})
    loop, _, _, _ = make(tmp_path, [turn(bash(f"echo {i}")) for i in range(10)], cfg=cfg)
    result = loop.run("task")
    assert result.reason == "max_steps" and result.steps == 3


def test_stops_on_token_budget(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_generated_tokens": 120}})
    loop, _, _, _ = make(tmp_path, [turn(bash(f"echo {i}"), gen=50) for i in range(10)], cfg=cfg)
    assert loop.run("task").reason == "token_budget"


def test_stops_on_wall_time(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_wall_s": 100}})
    loop, _, _, _ = make(tmp_path, [turn(bash(f"echo {i}")) for i in range(10)], cfg=cfg)
    ticks = iter(range(0, 10_000, 60))
    loop.clock = lambda: next(ticks)
    assert loop.run("task").reason == "max_wall_time"


def test_nudges_then_gives_up_when_model_stops_calling_tools(tmp_path: Path) -> None:
    loop, backend, _, _ = make(tmp_path, [turn(content="I will now look."), turn(content="Looking."),
                                          turn(content="Done I think.")])
    result = loop.run("task")
    assert result.reason == "stopped_without_finish" and result.summary == "Done I think."
    assert "no tool call" in backend.requests[1][-1]["content"]


def test_cut_off_turn_gets_a_continue_note(tmp_path: Path) -> None:
    loop, backend, _, _ = make(tmp_path, [turn(content="half a thou", done="length"), turn(FINISH)])
    assert loop.run("task").reason == "finished"
    assert "cut off" in backend.requests[1][-1]["content"]


def test_identical_calls_are_warned_then_stopped(tmp_path: Path) -> None:
    loop, backend, _, _ = make(tmp_path, [turn(bash("ls")) for _ in range(10)])
    result = loop.run("task")
    assert result.reason == "stuck_repeating" and result.steps == 4
    assert "same tool call" in backend.requests[3][-1]["content"]


def test_bad_calls_count_as_errors_but_failed_commands_do_not(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_consecutive_errors": 3}})
    failing = FakeBox({"bash": {"ok": True, "exit_code": 1, "output": "boom", "timed_out": False}})
    loop, _, _, _ = make(tmp_path, [turn(bash(f"false {i}")) for i in range(5)] + [turn(FINISH)],
                         box=failing, cfg=cfg)
    assert loop.run("task").reason == "finished"          # exit code 1 five times is fine

    loop, backend, box, _ = make(tmp_path, [turn(("rm_rf", {"x": i})) for i in range(5)], cfg=cfg)
    result = loop.run("task")
    assert result.reason == "too_many_errors" and result.tool_errors == 3
    assert box.requests == []                              # nothing unknown ever reached the box
    assert "no tool named" in backend.requests[1][-1]["content"]


def test_backend_error_is_retried_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("paddock.loop.time.sleep", lambda s: None)
    loop, _, _, _ = make(tmp_path, [BackendError("blip"), turn(FINISH)])
    assert loop.run("task").reason == "finished"
    loop, _, _, _ = make(tmp_path, [BackendError("down"), BackendError("down")])
    assert loop.run("task").reason == "backend_error"


def test_abort_flag_ends_the_run(tmp_path: Path) -> None:
    abort = threading.Event()
    loop, _, _, _ = make(tmp_path, [turn(bash("ls")), Aborted("x")], abort=abort)
    loop.abort_reason = lambda: "host RAM low"
    assert loop.run("task").reason == "aborted: host RAM low"
    abort.set()
    loop, backend, _, _ = make(tmp_path, [turn(FINISH)], abort=abort)
    assert loop.run("task").reason.startswith("aborted") and backend.requests == []


def test_lost_sandbox_ends_the_run(tmp_path: Path) -> None:
    loop, _, _, _ = make(tmp_path, [turn(bash("ls")), turn(FINISH)], box=FakeBox(explode_on="bash"))
    assert loop.run("task").reason == "sandbox_lost"


def test_finish_stops_later_calls_in_the_same_turn(tmp_path: Path) -> None:
    loop, _, box, _ = make(tmp_path, [turn(bash("a"), FINISH, bash("never"))])
    assert loop.run("task").reason == "finished"
    assert [r["cmd"] for r in box.requests] == ["a"]


def test_generation_room_shrinks_as_context_fills(tmp_path: Path) -> None:
    cfg = load_config(overrides={"model": {"options": {"num_ctx": 4096}, "max_tokens_per_turn": 6000}})
    seen: list[int] = []
    loop, backend, _, _ = make(tmp_path, [turn(FINISH)], cfg=cfg)
    real = backend.chat
    backend.chat = lambda messages, tools, abort=None, options=None, **k: (  # type: ignore[method-assign]
        seen.append(options["num_predict"]), real(messages, tools))[1]
    loop.run("task")
    assert 0 < seen[0] < 4096     # never asks for more tokens than fit in the window


# ---- compaction -----------------------------------------------------------------
def history(n_steps: int, output_chars: int = 4000) -> list[dict[str, Any]]:
    msgs: list[dict[str, Any]] = [{"role": "system", "content": "S" * 500}, {"role": "user", "content": "task"}]
    for i in range(n_steps):
        msgs.append({"role": "assistant", "content": "", "thinking": "t" * 800,
                     "tool_calls": [{"function": {"name": "bash", "arguments": {"command": f"c{i}"}}}]})
        msgs.append({"role": "tool", "tool_name": "bash", "content": f"{i}:" + "x" * output_chars})
    return msgs


def total(msgs: list[dict[str, Any]]) -> int:
    return sum(message_chars(m) for m in msgs)


def test_protected_count_is_a_budget_not_a_fixed_number() -> None:
    msgs = history(10)                                  # each step is about 4,900 characters
    assert protected_count(msgs, 0) == 2                # always the last step
    assert protected_count(msgs, 10_000) == 4           # two steps fit
    assert protected_count(msgs, 10_000_000) == 20      # everything but system + task
    assert protected_count(msgs[:2], 10_000) == 0


def test_compact_stubs_oldest_outputs_first_and_keeps_recent() -> None:
    msgs = history(10)
    recent = [dict(m) for m in msgs[-4:]]
    stats = compact(msgs, 30_000, protect_chars=10_000)
    assert total(msgs) <= 30_000 and stats["stubbed"] > 0 and stats["deleted"] == 0
    assert msgs[0]["content"] == "S" * 500 and msgs[1]["content"] == "task"
    assert msgs[-4:] == recent
    assert "removed by the harness" in msgs[3]["content"]


def test_a_stub_never_changes_again() -> None:
    """Second compaction must leave the already-stubbed front byte-identical (cache survives)."""
    msgs = history(10)
    compact(msgs, 30_000, protect_chars=10_000)
    front = [dict(m) for m in msgs[:8]]
    msgs.extend(history(4)[2:])
    compact(msgs, 30_000, protect_chars=10_000)
    assert msgs[:8] == front


def test_compact_does_nothing_when_already_small() -> None:
    msgs = history(3)
    snapshot = [dict(m) for m in msgs]
    assert compact(msgs, 10_000_000, 10_000, 10_000_000) == {"stubbed": 0, "thinking_dropped": 0, "deleted": 0,
                                                             "recent_cut": 0}
    assert msgs == snapshot


def test_compact_last_resort_deletes_whole_steps_and_keeps_pairs() -> None:
    msgs = history(12, output_chars=100)   # nothing big to stub: must drop thinking, then delete
    compact(msgs, 5000, protect_chars=2500)
    assert total(msgs) <= 5000
    assert msgs[0]["role"] == "system" and msgs[1]["role"] == "user"
    assert msgs[2]["role"] == "assistant"          # no orphan tool result at the front
    for a, b in zip(msgs[2:], msgs[3:]):
        if a["role"] == "assistant" and a.get("tool_calls"):
            assert b["role"] == "tool"


def test_loop_compacts_when_context_passes_high_water(tmp_path: Path) -> None:
    cfg = load_config(overrides={"model": {"options": {"num_ctx": 8192}}})
    big = FakeBox({"bash": {"ok": True, "exit_code": 0, "output": "y" * 9000, "timed_out": False}})

    def counting(i: int) -> Any:
        # A fake server whose token count follows the real size of what it was sent
        # (4 characters per token), the way a real tokenizer would.
        def reply(messages: list[dict[str, Any]]) -> Turn:
            tokens = (sum(message_chars(m) for m in messages) + 3000) // 4
            assert tokens + 50 <= 8192, "the harness sent more than the window holds"
            return turn(bash(f"cat f{i}"), prompt=tokens)
        return reply

    script = [counting(i) for i in range(12)] + [turn(FINISH)]
    loop, backend, _, log_path = make(tmp_path, script, box=big, cfg=cfg)
    result = loop.run("task")
    assert result.reason == "finished" and result.compactions >= 2
    events = [e for e in read_events(log_path) if e["kind"] == "compaction"]
    assert all(e["tokens_after"] < e["tokens_before"] for e in events)
    assert sum(e["stubbed"] + e["deleted"] for e in events) > 0
    assert backend.requests[-1][0]["role"] == "system" and backend.requests[-1][1]["content"] == "task"
    # Worst case on purpose: the smallest window, every output at its size limit.
    # Even then most turns must go by without a cut, or the cache is useless.
    assert result.compactions <= result.steps // 3


def test_compact_stage_four_cuts_recent_outputs_only_when_nothing_else_fits() -> None:
    msgs = history(4, output_chars=20_000)
    compact(msgs, 30_000, protect_chars=70_000)     # no hard limit given: protected messages stay whole
    assert all(len(m["content"]) > 19_000 for m in msgs[-6:] if m["role"] == "tool")
    stats = compact(msgs, 30_000, protect_chars=70_000, hard_chars=30_000)
    assert stats["recent_cut"] >= 1 and total(msgs) <= 30_000
    cut = [m for m in msgs if m["role"] == "tool" and "removed by the harness to fit" in m["content"]]
    assert cut and cut[0]["content"].startswith("1:x")      # oldest of the protected ones goes first
    assert len(msgs[-1]["content"]) > 19_000                # the newest output is the last to be cut


def test_tool_output_cap_follows_the_window(tmp_path: Path) -> None:
    from paddock.config import SandboxConfig
    small = Toolbox(FakeBox(), SandboxConfig(), tmp_path / "f.jsonl", num_ctx=8192)
    large = Toolbox(FakeBox(), SandboxConfig(), tmp_path / "f.jsonl", num_ctx=65536)
    assert small.out_cap == int(8192 * 3.5 / 6) and large.out_cap == 12000


# ---- found by review A: stop rules must hold INSIDE a turn, not only between turns ----------
def test_abort_stops_the_remaining_calls_of_a_turn(tmp_path: Path) -> None:
    abort = threading.Event()
    box = FakeBox(on_call=lambda request: abort.set())       # the watchdog trips during the first command
    loop, _, box, _ = make(tmp_path, [turn(bash("one"), bash("two"), bash("three")), turn(FINISH)],
                           box=box, abort=abort)
    loop.abort_reason = lambda: "STOP file found"
    result = loop.run("task")
    assert result.reason == "aborted: STOP file found"
    assert [r["cmd"] for r in box.requests] == ["one"]         # "two" and "three" never ran


def test_wall_time_stops_the_remaining_calls_of_a_turn(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_wall_s": 100}})
    now = [0.0]
    box = FakeBox(on_call=lambda request: now.__setitem__(0, now[0] + 70))   # every command takes 70 s
    loop, _, box, _ = make(tmp_path, [turn(bash("one"), bash("two"), bash("three"))], box=box, cfg=cfg)
    loop.clock = lambda: now[0]
    assert loop.run("task").reason == "max_wall_time"
    assert [r["cmd"] for r in box.requests] == ["one", "two"]
    # and no command is ever given longer than the run has left
    assert [r["timeout_s"] for r in box.requests] == [100, 30]


def test_nudges_count_text_only_turns_in_a_row(tmp_path: Path) -> None:
    script = [turn(content="thinking aloud"), turn(bash("ls")), turn(content="more talk"),
              turn(bash("ls -l")), turn(content="and more"), turn(FINISH)]
    loop, _, _, _ = make(tmp_path, script)
    assert loop.run("task").reason == "finished"               # three text-only turns, never three in a row


def test_turns_left_warning_is_sent_once_even_on_a_text_only_step(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_steps": 5}})   # the warning is due at step 4
    script = [turn(bash("a")), turn(bash("b")), turn(bash("c")), turn(content="hm"), turn(bash("d"))]
    loop, backend, _, _ = make(tmp_path, script, cfg=cfg)
    assert loop.run("task").reason == "max_steps"
    last = backend.requests[4]
    warnings = [m for m in last if m["role"] == "user" and "turns left" in m["content"]]
    assert len(warnings) == 1 and "no tool call" in warnings[0]["content"]      # one message, both notes


def test_partial_result_survives_a_crash_inside_the_loop(tmp_path: Path) -> None:
    from paddock.transcript import TranscriptFull
    box = FakeBox({"bash": {"ok": True, "exit_code": 0, "output": "z" * 3000, "timed_out": False}})
    backend = MockBackend([turn(bash("a")), turn(bash("b")), turn(bash("c"))])
    toolbox = Toolbox(box, Config().sandbox, tmp_path / "f.jsonl", num_ctx=16384)
    loop = AgentLoop(backend, toolbox, Config(), Transcript(tmp_path / "small.jsonl", 6000))
    with pytest.raises(TranscriptFull):
        loop.run("task")
    assert loop.result.steps >= 1 and loop.result.tool_calls >= 1    # the runner reports these, not zeros


def test_token_budget_still_counts_when_the_server_omits_the_count(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_generated_tokens": 100}})
    script = [turn(bash(f"echo {i}"), content="x" * 700, gen=0) for i in range(10)]
    loop, _, _, _ = make(tmp_path, script, cfg=cfg)
    result = loop.run("task")
    assert result.reason == "token_budget" and result.steps == 1


def test_a_malformed_answer_from_the_box_is_an_error_not_a_crash(tmp_path: Path) -> None:
    bad = FakeBox({"bash": {"ok": True, "exit_code": 0, "output": "x", "duration_ms": "soon"}})
    loop, backend, _, _ = make(tmp_path, [turn(bash("ls")), turn(FINISH)], box=bad)
    assert loop.run("task").reason == "finished"
    assert "could not be used" in backend.requests[1][-1]["content"]
