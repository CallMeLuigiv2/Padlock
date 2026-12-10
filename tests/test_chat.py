"""Chat mode, tested with a scripted model, a fake box and a fake keyboard. No GPU, no Docker."""
from __future__ import annotations

import io
import os
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from paddock import runner
from paddock.backend import Aborted, BackendError, MockBackend, ToolCall, Turn, TurnMetrics
from paddock.chat import (ENDINGS, KEEP_ALIVE, NOT_RUN, ChatFront, ChatLoop, Printer, chat_main, command_of,
                          compact_chat,
                          chat_system_prompt, describe)
from paddock.cli import main as cli_main
from paddock.config import Config, load_config
from paddock.console import KeyConsole, LineConsole, _Screen
from paddock.loop import NOTE, message_chars
from paddock.runner import PreflightError
from paddock.sandbox import SandboxError
from paddock.tools import Toolbox, ToolResult
from paddock.transcript import Transcript, read_events
from test_loop import FakeBox, bash
from test_review import TEARDOWN, TEARDOWN_AFTER_STOP, Lifecycle


def turn(*calls: tuple[str, Any], content: str = "", done: str = "stop", gen: int = 50) -> Turn:
    return Turn(content=content, thinking="thinking about it", tool_calls=[ToolCall(n, a) for n, a in calls],
                metrics=TurnMetrics(prompt_tokens=1000, gen_tokens=gen, gen_ms=1000, done_reason=done))


def say(text: str, done: str = "stop") -> Turn:
    return turn(content=text, done=done)


def make_chat(tmp_path: Path, script: list[Any], box: FakeBox | None = None, cfg: Config | None = None,
              abort: threading.Event | None = None) -> tuple[ChatLoop, MockBackend, FakeBox, Path]:
    cfg = cfg or Config()
    box = box or FakeBox()
    backend = MockBackend(script)
    log_path = tmp_path / "t.jsonl"
    toolbox = Toolbox(box, cfg.sandbox, tmp_path / "findings.jsonl", num_ctx=cfg.model.options["num_ctx"],
                      exclude=("finish",))
    return ChatLoop(backend, toolbox, cfg, Transcript(log_path, 10_000_000), abort), backend, box, log_path


# ---- the loop: one message at a time -------------------------------------------------------------------
def test_a_plain_answer_ends_the_turn_and_the_conversation_is_kept(tmp_path: Path) -> None:
    loop, backend, box, log_path = make_chat(tmp_path, [turn(bash("ls")), say("two files"), say("yes")])
    stop = threading.Event()
    first = loop.ask("what is here?", stop)
    assert (first.ended, first.text, first.steps, first.fatal) == ("answered", "two files", 2, False)
    second = loop.ask("sure?", stop)
    assert (second.ended, second.text, second.steps) == ("answered", "yes", 1)
    # The speed property, across messages too: every request starts with the one before it, unchanged.
    for earlier, later in zip(backend.requests, backend.requests[1:]):
        assert later[: len(earlier)] == earlier and len(later) > len(earlier)
    assert backend.requests[-1][-1] == {"role": "user", "content": "sure?"}
    assert loop.result.steps == 3 and loop.result.tool_calls == 1 and loop.result.gen_tokens == 150
    assert [e["kind"] for e in read_events(log_path)] == ["user", "turn", "tool", "turn", "reply",
                                                          "user", "turn", "reply"]


def test_chat_has_no_finish_tool(tmp_path: Path) -> None:
    loop, backend, _, _ = make_chat(tmp_path, [turn(("finish", {"summary": "x"})), say("done")])
    names = [s["function"]["name"] for s in loop.toolbox.specs]
    assert "finish" not in names and names[0] == "bash"
    assert "finish" not in chat_system_prompt(Config())
    assert chat_system_prompt(Config()) == chat_system_prompt(Config())      # byte-identical: the cache depends on it
    # A model that calls it anyway reads an error and goes on; the session does not end.
    reply = loop.ask("go", threading.Event())
    assert reply.ended == "answered" and "there is no tool named" in backend.requests[1][3]["content"]


def test_esc_between_two_calls_answers_every_call_and_the_model_is_told_next_time(tmp_path: Path) -> None:
    stop = threading.Event()
    box = FakeBox(on_call=lambda request: stop.set())            # "Esc" while the first command runs
    loop, backend, _, _ = make_chat(tmp_path, [turn(bash("a"), bash("b")), say("understood")], box=box)
    reply = loop.ask("do two things", stop)
    assert (reply.ended, reply.fatal) == ("interrupted", False)
    assert [r["cmd"] for r in box.requests] == ["a"]             # the second command never ran
    answers = [m["content"] for m in loop.messages if m["role"] == "tool"]
    assert len(answers) == 2 and answers[1] == NOT_RUN           # but it has an answer in the history
    after = loop.ask("carry on", threading.Event())
    assert after.ended == "answered"
    sent = backend.requests[-1][-1]["content"]
    assert sent.startswith("[" + NOTE) and "stopped your previous turn" in sent and sent.endswith("carry on")
    assert loop._carry == ""                                     # said once, not with every later message


def test_a_stop_before_the_first_of_three_calls_answers_all_three(tmp_path: Path) -> None:
    stop = threading.Event()

    def and_then_esc(messages: list[dict[str, Any]]) -> Turn:
        stop.set()                                               # "Esc" just as the reply is complete
        return turn(bash("a"), bash("b"), bash("c"))

    loop, _, box, _ = make_chat(tmp_path, [and_then_esc])
    assert loop.ask("three things", stop).ended == "interrupted"
    assert box.requests == []
    assert [m["content"] for m in loop.messages if m["role"] == "tool"] == [NOT_RUN] * 3


def test_a_lost_box_answers_every_call_of_the_turn(tmp_path: Path) -> None:
    loop, _, _, _ = make_chat(tmp_path, [turn(bash("a"), bash("b"), bash("c"))], box=FakeBox(explode_on="bash"))
    assert loop.ask("go", threading.Event()).ended == "sandbox_lost"
    assert [m["content"] for m in loop.messages if m["role"] == "tool"] == [NOT_RUN] * 3


def test_an_interrupted_command_is_not_reported_as_the_end_of_the_run(tmp_path: Path) -> None:
    stop = threading.Event()

    def interrupted(request: dict[str, Any]) -> None:
        stop.set()

    box = FakeBox(answers={"bash": {"ok": False, "error": "stopped: the run is being ended by the harness"}},
                  on_call=interrupted)
    loop, _, _, _ = make_chat(tmp_path, [turn(bash("sleep 500"))], box=box)
    assert loop.ask("wait", stop).ended == "interrupted"
    assert [m["content"] for m in loop.messages if m["role"] == "tool"] == [
        "stopped: the person interrupted this command"]


def test_a_watchdog_alarm_ends_the_session_and_not_only_the_turn(tmp_path: Path) -> None:
    abort, stop = threading.Event(), threading.Event()
    box = FakeBox(on_call=lambda request: (abort.set(), stop.set()))
    loop, _, _, _ = make_chat(tmp_path, [turn(bash("a"), bash("b"))], box=box, abort=abort)
    reply = loop.ask("go", stop)
    assert reply.fatal and reply.ended.startswith("aborted")


def test_a_lost_box_ends_the_session(tmp_path: Path) -> None:
    loop, _, _, _ = make_chat(tmp_path, [turn(bash("a"))], box=FakeBox(explode_on="bash"))
    reply = loop.ask("go", threading.Event())
    assert (reply.ended, reply.fatal) == ("sandbox_lost", True)
    assert loop.messages[-1]["role"] == "tool"                   # the call still has an answer


def test_the_turn_limit_counts_per_message(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_steps": 2}})
    script = [turn(bash("1")), turn(bash("2")), turn(bash("3")), say("done")]
    loop, backend, _, _ = make_chat(tmp_path, script, cfg=cfg)
    first = loop.ask("a long job", threading.Event())
    assert (first.ended, first.steps, first.fatal) == ("max_steps", 2, False)
    second = loop.ask("go on", threading.Event())
    assert (second.ended, second.steps) == ("answered", 2)       # a fresh allowance, not the rest of the old one
    assert "max_steps" in backend.requests[2][-1]["content"]     # and the model knows why it was stopped


def test_the_time_limit_counts_per_message(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_wall_s": 100}})
    loop, _, _, _ = make_chat(tmp_path, [turn(bash(str(i))) for i in range(10)], cfg=cfg)
    ticks = iter(range(0, 10_000, 60))
    loop.clock = lambda: next(ticks)
    assert loop.ask("go", threading.Event()).ended == "max_wall_time"
    # Per MESSAGE: the next one starts with the whole allowance, however late it is in the session.
    again = loop.ask("go on", threading.Event())
    assert again.ended == "max_wall_time" and again.steps >= 1


def test_the_token_limit_counts_per_message(tmp_path: Path) -> None:
    cfg = load_config(overrides={"budget": {"max_generated_tokens": 120}})
    loop, _, _, _ = make_chat(tmp_path, [turn(bash(str(i))) for i in range(10)] + [say("x")], cfg=cfg)
    assert loop.ask("go", threading.Event()).ended == "token_budget"
    assert loop.ask("more", threading.Event()).gen_tokens >= 50  # the next message may write again


def test_a_generation_stopped_half_way_is_an_interruption_not_an_error(tmp_path: Path) -> None:
    stop = threading.Event()

    def cut(messages: list[dict[str, Any]]) -> Turn:
        stop.set()
        raise Aborted("aborted during generation")

    loop, _, _, _ = make_chat(tmp_path, [cut])
    reply = loop.ask("write a lot", stop)
    assert (reply.ended, reply.fatal, reply.steps) == ("interrupted", False, 0)


def test_two_failures_of_the_model_server_end_the_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("paddock.chat.time.sleep", lambda s: None)
    loop, _, _, _ = make_chat(tmp_path, [BackendError("gone"), BackendError("still gone")])
    reply = loop.ask("hello", threading.Event())
    assert (reply.ended, reply.fatal) == ("backend_error", True) and "still gone" in reply.text


def test_one_failure_of_the_model_server_is_tried_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("paddock.chat.time.sleep", lambda s: None)
    loop, _, _, _ = make_chat(tmp_path, [BackendError("blip"), say("here")])
    assert loop.ask("hello", threading.Event()).text == "here"


def test_an_answer_with_only_thinking_is_asked_about_once(tmp_path: Path) -> None:
    loop, backend, _, _ = make_chat(tmp_path, [say(""), say("here it is")])
    reply = loop.ask("well?", threading.Event())
    assert (reply.ended, reply.text, reply.steps) == ("answered", "here it is", 2)
    assert backend.requests[1][-1]["content"].startswith(NOTE)
    (tmp_path / "b").mkdir()
    again, _, _, _ = make_chat(tmp_path / "b", [say(""), say("")])
    empty = again.ask("well?", threading.Event())
    assert (empty.ended, empty.text, empty.steps) == ("answered", "", 2)     # asked once, then taken as it is


def test_an_answer_cut_off_by_the_length_limit_is_continued(tmp_path: Path) -> None:
    loop, _, _, _ = make_chat(tmp_path, [say("part one", done="length"), say("part two")])
    reply = loop.ask("explain", threading.Event())
    assert (reply.ended, reply.text, reply.steps) == ("answered", "part two", 2)


def chat_history(exchanges: int, steps: int = 2, output: int = 2000) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """[system, REQ1, steps, ANSWER1, REQ2, ... , REQn, steps] and the request messages themselves."""
    messages: list[dict[str, Any]] = [{"role": "system", "content": "s"}]
    asked = []
    for n in range(1, exchanges + 1):
        asked.append({"role": "user", "content": f"REQ{n}"})
        messages.append(asked[-1])
        for i in range(steps):
            messages.append({"role": "assistant", "content": "", "thinking": "t" * 200,
                             "tool_calls": [{"function": {"name": "bash", "arguments": {"command": f"c{n}.{i}"}}}]})
            messages.append({"role": "tool", "tool_name": "bash", "content": f"out{n}.{i} " + "x" * output})
        if n < exchanges:
            messages.append({"role": "assistant", "content": f"ANSWER{n}"})
    return messages, asked


def shape(messages: list[dict[str, Any]]) -> list[str]:
    """The requests and answers that are left, in order."""
    return [m["content"] for m in messages if m["role"] == "user" or (m["role"] == "assistant" and m["content"])]


def test_compaction_removes_whole_old_exchanges_and_never_a_question_without_its_answer() -> None:
    """Review E, finding 2. The generic `compact` left [REQ1, ANSWER2, REQ3]: an old question, another's answer."""
    from paddock.loop import compact

    def in_pairs(left: list[str]) -> bool:
        """Starts with a question, ends with the current one, and every answer follows its own question."""
        return (left[0].startswith("REQ") and left[-1] == "REQ3"
                and all(a == "REQ" + b[6:] for a, b in zip(left, left[1:]) if b.startswith("ANSWER")))

    seen: set[tuple[str, ...]] = set()
    generic_faults = 0
    for target in range(500, 16_000, 250):                            # from "cut nearly everything" to "cut nothing"
        generic, _ = chat_history(3)
        compact(generic, target, protect_chars=1500)
        generic_faults += not in_pairs(shape(generic))
        messages, asked = chat_history(3)
        stats = compact_chat(messages, asked, target, protect_chars=1500)
        left = shape(messages)
        assert in_pairs(left), (target, left)
        assert stats["exchanges_deleted"] == 3 - sum(1 for x in left if x.startswith("REQ"))
        assert messages[0]["role"] == "system" and any(messages[1] is a for a in asked)
        seen.add(tuple(left))
    assert generic_faults > 0                                         # the control: the generic rule does go wrong here
    assert {("REQ3",), ("REQ2", "ANSWER2", "REQ3"), ("REQ1", "ANSWER1", "REQ2", "ANSWER2", "REQ3")} <= seen


def test_compaction_of_the_current_exchange_keeps_its_request_and_whole_steps() -> None:
    messages, asked = chat_history(1, steps=8)
    stats = compact_chat(messages, asked, target_chars=3000, protect_chars=2500)
    assert messages[1] is asked[0] and stats["deleted"] > 0 and stats["exchanges_deleted"] == 0
    for before, message in zip(messages, messages[1:]):
        if message["role"] == "tool":
            assert before["role"] == "assistant"                      # never a result without its call
    # Stage 5: a history that cannot be cut any further still has to fit.
    messages, asked = chat_history(1, steps=1, output=50_000)
    assert compact_chat(messages, asked, 3000, 2500, hard_chars=4000)["recent_cut"] == 1
    assert len(messages[-1]["content"]) < 2000


def test_the_model_is_told_when_old_exchanges_were_removed(tmp_path: Path) -> None:
    cfg = load_config(overrides={"model": {"options": {"num_ctx": 4096}}})
    box = FakeBox(answers={"bash": {"ok": True, "exit_code": 0, "output": "x" * 3000, "timed_out": False,
                                    "duration_ms": 5}})

    def counted(reply: Turn) -> Any:
        def answer(messages: list[dict[str, Any]]) -> Turn:
            reply.metrics.prompt_tokens = int(sum(message_chars(m) for m in messages) / 3.5)
            return reply
        return answer

    # A long ANSWER in the first exchange: stubbing old tool output cannot shrink
    # that, so the only way to make room is to let the whole exchange go.
    long_answer = "first answer " + "y" * 6000
    script = ([counted(turn(bash("a"))), counted(say(long_answer))]
              + [counted(turn(bash(f"b{i}"))) for i in range(3)] + [counted(say("second answer"))])
    loop, backend, _, _ = make_chat(tmp_path, script, box=box, cfg=cfg)
    loop.ask("first question", threading.Event())
    assert loop.ask("second question", threading.Event()).ended == "answered"
    assert loop.result.compactions >= 1
    last = backend.requests[-1]
    users = [m["content"] for m in last if m["role"] == "user"]
    assert users[0] == "second question" and not any("first question" in u for u in users)
    assert any(u.startswith(NOTE) and "oldest exchange with the person was removed" in u for u in users)
    assert not any(m.get("content") == long_answer for m in last)
    assert len(loop._asked) == 1


def test_a_long_turn_in_a_small_window_keeps_a_well_formed_history(tmp_path: Path) -> None:
    cfg = load_config(overrides={"model": {"options": {"num_ctx": 4096}}})
    box = FakeBox(answers={"bash": {"ok": True, "exit_code": 0, "output": "x" * 3000, "timed_out": False,
                                    "duration_ms": 5}})
    def counted(reply: Turn) -> Any:
        """A fake server whose token count follows the real size of what it was sent."""
        def answer(messages: list[dict[str, Any]]) -> Turn:
            reply.metrics.prompt_tokens = int(sum(message_chars(m) for m in messages) / 3.5)
            return reply
        return answer

    script = [say("hello")] + [counted(turn(bash(f"echo {i}"))) for i in range(14)] + [say("all done")]
    loop, backend, _, _ = make_chat(tmp_path, script, box=box, cfg=cfg)
    loop.ask("hi", threading.Event())
    reply = loop.ask("run fourteen commands", threading.Event())
    assert reply.ended == "answered" and loop.result.compactions >= 1
    for sent in backend.requests:
        for before, message in zip(sent, sent[1:]):
            if message["role"] == "tool":            # never a result without the call that produced it
                assert before["role"] in ("assistant", "tool")
    assert any("run fourteen commands" in m["content"] for m in backend.requests[-1] if m["role"] == "user")


def test_forget_starts_a_new_conversation(tmp_path: Path) -> None:
    loop, backend, _, _ = make_chat(tmp_path, [say("one"), say("two")])
    loop.ask("first", threading.Event())
    loop.forget()
    loop.ask("second", threading.Event())
    assert [m["role"] for m in backend.requests[-1]] == ["system", "user"]
    assert backend.requests[-1][0] == backend.requests[0][0]     # the same system prompt, so the cache holds


# ---- what reaches the screen ---------------------------------------------------------------------------
def test_text_from_the_model_cannot_send_escape_codes_to_the_terminal() -> None:
    out = io.StringIO()
    printer = Printer(_Screen(out))
    printer.text("thinking", "a plan\x1b[2J")
    printer.text("content", "done\x1b]52;c;AAAA\x07")
    printer.tool("call", ToolCall("bash", {"command": "echo \x1b[31mhi"}), None)
    printer.tool("result", ToolCall("bash", {}), ToolResult(True, "exit code 0\n\x1b[0mhi‮"))
    printer.tool("call", ToolCall("no\x1bsuch", {"x": "\x9b"}), None)
    shown = out.getvalue()
    assert "\x1b" not in shown and "\x07" not in shown and "\x9b" not in shown and "‮" not in shown
    assert "\\x1b" in shown                                      # spelled out, not removed


def test_describe_survives_whatever_the_model_sends() -> None:
    for arguments in (None, "text", 5, [1], {"command": None}, {"command": ["a"]}, {"path": {"x": 1}},
                      {"content": 7, "severity": None, "title": "t\nu"}):
        for name in ("bash", "read_file", "write_file", "edit_file", "report_finding", "nope"):
            assert isinstance(describe(ToolCall(name, arguments)), str)
    assert describe(ToolCall("bash", {"command": "pytest -q\nrm -rf x"})) == "$ pytest -q ..."


def test_a_hidden_thinking_stream_is_one_line(tmp_path: Path) -> None:
    out = io.StringIO()
    printer = Printer(_Screen(out), show_thinking=False)
    for piece in ("secret ", "plan ", "here"):
        printer.text("thinking", piece)
    printer.text("content", "the answer")
    assert "secret" not in out.getvalue() and out.getvalue().count("thinking ...") == 1
    assert "the answer" in out.getvalue()


# ---- the keyboard -------------------------------------------------------------------------------------------
PAUSE = object()      # nothing arrives for a moment: the difference between typing and pasting


class FakeKeys:
    def __init__(self, *items: Any):
        self.queue: list[Any] = []
        for item in items:
            self.queue.extend(list(item) if isinstance(item, str) else [item])
        self._pause_from: float | None = None

    def kbhit(self) -> bool:
        while self.queue and self.queue[0] is PAUSE:
            if self._pause_from is None:
                self._pause_from = time.monotonic()
            if time.monotonic() - self._pause_from < 0.08:
                return False
            self.queue.pop(0)
            self._pause_from = None
        return bool(self.queue)

    def getwch(self) -> str:
        return self.queue.pop(0)


def read(*items: Any, abort: threading.Event | None = None, idle: Any = None) -> tuple[str | None, str]:
    out = io.StringIO()
    console = KeyConsole(out, FakeKeys(*items))
    return console.read_message("you> ", abort or threading.Event(), idle), out.getvalue()


def test_a_typed_line_is_sent_by_enter() -> None:
    text, shown = read("hello there", "\r")
    assert text == "hello there" and shown.startswith("you> hello there")


def test_a_pasted_block_arrives_as_one_message() -> None:
    assert read("line one", "\r", "line two", "\r", "line three", "\r")[0] == "line one\nline two\nline three"


def test_two_typed_lines_are_two_messages() -> None:
    out = io.StringIO()
    console = KeyConsole(out, FakeKeys("first", "\r", PAUSE, "second", "\r"))
    assert console.read_message("you> ", threading.Event()) == "first"
    assert console.read_message("you> ", threading.Event()) == "second"


def test_backslash_then_enter_is_a_line_break() -> None:
    assert read("a\\", "\r", PAUSE, "b", "\r")[0] == "a\nb"


def test_backspace_escape_and_keys_that_are_not_text() -> None:
    assert read("helo", "\x08", "lo", "\r")[0] == "hello"
    text, shown = read("junk", "\x1b", PAUSE, "ok", "\r")
    assert text == "ok" and "(cleared)" in shown
    arrow = FakeKeys("\xe0", "H", "\x00", ";", "x", "\x07", "\r")
    arrow.next_is_text = lambda: False if arrow.queue[0] == "\xe0" else None    # type: ignore[attr-defined]
    assert KeyConsole(io.StringIO(), arrow).read_message("you> ", threading.Event()) == "x"   # arrow, F1, bell: dropped
    assert read("\r", PAUSE, "  ", "\r", PAUSE, "real", "\r")[0] == "real"  # empty lines send nothing
    text, shown = read("a", "\t", "\x08", "b", "\r")
    assert text == "ab" and "\b \b" * 4 in shown                  # a tab is four spaces, and goes as four


# The next six are what review E found in the first version of the reader.
def test_a_pasted_backslash_at_the_end_of_a_line_stays() -> None:
    assert read("pip install \\", "\r", "  foo", "\r")[0] == "pip install \\\n  foo"


def test_a_message_that_ends_in_a_backslash_can_be_sent() -> None:
    text, shown = read("see C:\\temp\\", "\r", PAUSE, "\r")
    assert text == "see C:\\temp\\"
    assert read("a\\", "\r", PAUSE, "b", "\r", PAUSE)[0] == "a\nb"            # and the line break still works


def test_ctrl_j_is_a_line_break_and_a_pasted_windows_line_end_is_one_break() -> None:
    assert read("one", "\n", PAUSE, "two", "\r")[0] == "one\ntwo"
    assert read("one", "\r", "\n", "two", "\r", "\n", "three", "\r")[0] == "one\ntwo\nthree"


def test_an_escape_character_inside_pasted_text_does_not_clear_it() -> None:
    text, shown = read("red ", "\x1b", "[31mtext", "\r")
    assert text == "red [31mtext" and "(cleared)" not in shown and "\x1b" not in shown


def test_the_letter_a_grave_is_not_taken_for_an_arrow_key() -> None:
    class Console(FakeKeys):
        """A keyboard that can say, as the real console can, whether the waiting key is a character."""
        def next_is_text(self) -> bool:
            return self.queue[0] != "ARROW" and self.queue[0] != "\xe0" or self.text_e0

    keys = Console("voil", "\xe0", " tout", "\r")
    keys.text_e0 = True
    assert KeyConsole(io.StringIO(), keys).read_message("you> ", threading.Event()) == "voil\xe0 tout"
    keys = Console("up", "\xe0", "H", "x", "\r")
    keys.text_e0 = False
    assert KeyConsole(io.StringIO(), keys).read_message("you> ", threading.Event()) == "upx"

    class RealPrefix(Console):
        """As the real `getwch` behaves: the second code of an arrow key is not seen by `kbhit`."""
        def kbhit(self) -> bool:
            return super().kbhit() and self.queue[0] != "s"

    keys = RealPrefix("a", "\xe0", "s", PAUSE, "b", "\r")          # Ctrl+Left, typed between two letters
    keys.text_e0 = False
    assert KeyConsole(io.StringIO(), keys).read_message("you> ", threading.Event()) == "ab"
    # A lone 0xE0 with nothing behind it must not make the reader wait for a second code.
    lone = KeyConsole(io.StringIO(), FakeKeys("\xe0"))
    assert lone.escape_pressed() is False


def test_an_emoji_arrives_in_two_halves_and_is_kept_whole() -> None:
    text, shown = read("ok ", "\ud83d", "\ude00", "\x08", "!", "\r")
    assert text == "ok !" and "\U0001F600" in shown and "\b \b\b \b" in shown
    assert read("ok ", "\ud83d", "\ude00", "\r")[0] == "ok \U0001F600"


def test_an_alarm_ends_the_wait_for_a_message() -> None:
    abort = threading.Event()
    abort.set()
    assert read(abort=abort)[0] is None


def test_idle_is_reported_while_nothing_is_typed() -> None:
    abort, seen = threading.Event(), []

    def idle(seconds: float) -> bool:
        seen.append(seconds)
        if len(seen) == 3:
            abort.set()
        return len(seen) == 1

    text, shown = read("half a li", abort=abort, idle=idle)
    assert text is None and len(seen) == 3 and seen == sorted(seen)
    assert shown.count("you> ") == 2 and shown.count("half a li") == 2      # shown again after the note


def test_ctrl_c_and_ctrl_z() -> None:
    with pytest.raises(KeyboardInterrupt):
        read("abc", "\x03")
    assert read("\x1a")[0] is None
    assert read("a", "\x1a", "\r")[0] == "a"                      # only on an empty line


def test_escape_while_the_model_works() -> None:
    console = KeyConsole(io.StringIO(), FakeKeys("ab", "\x1b", "c"))
    assert console.escape_pressed() is True and console.escape_pressed() is False
    assert KeyConsole(io.StringIO(), FakeKeys("typed ahead")).escape_pressed() is False
    with pytest.raises(KeyboardInterrupt):
        KeyConsole(io.StringIO(), FakeKeys("\x03")).escape_pressed()


def test_input_that_is_not_a_keyboard_is_read_line_by_line() -> None:
    out = io.StringIO()
    console = LineConsole(out, io.StringIO("first\n\n  second  \n"))
    got = [console.read_message("you> ", threading.Event()) for _ in range(4)]
    assert got == ["first", "second", None, None] and console.escape_pressed() is False
    assert "you> first" in out.getvalue()


def test_an_alarm_ends_the_wait_on_a_pipe_that_stays_open_and_silent() -> None:
    """Review E, finding 4: `readline` on such a pipe never returns, and the abort flag was only looked at after it."""
    read_end, write_end = os.pipe()
    abort = threading.Event()
    try:
        with os.fdopen(read_end, "r", encoding="utf-8") as source:
            console = LineConsole(io.StringIO(), source)
            threading.Timer(0.3, abort.set).start()
            started = time.monotonic()
            assert console.read_message("you> ", abort) is None
            assert time.monotonic() - started < 2.0
            os.write(write_end, b"late\n")           # lets the helper thread finish, so the pipe can be closed
            os.close(write_end)
            write_end = -1
            time.sleep(0.2)
    finally:
        if write_end != -1:
            os.close(write_end)


# ---- the session: commands, idling, endings ----------------------------------------------------------------
class ScriptedConsole:
    """Messages to send, in order. An item may be a function of `idle`, to act before answering."""

    def __init__(self, *items: Any, escape: Any = None):
        self.items, self.shown, self.escape = list(items), [], escape

    def read_message(self, prompt: str, abort: threading.Event, idle: Any = None) -> str | None:
        if abort.is_set() or not self.items:
            return None
        item = self.items.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item(idle) if callable(item) else item

    def escape_pressed(self) -> bool:
        return self.escape() if self.escape else False

    def write(self, text: str, style: str = "") -> None:
        self.shown.append(text)

    @property
    def text(self) -> str:
        return "".join(self.shown)


class ChatBackend(MockBackend):
    unloads = 0

    def unload(self) -> None:
        self.unloads += 1


class DiffBox(FakeBox):
    def export_changes(self, baseline: Any, run_dir: Path) -> dict[str, Any]:
        (run_dir / "changes.patch").write_text("--- /dev/null\n+++ b/x.py\n+print('\x1b[2J')\n", encoding="utf-8")
        return {"counts": {"added": 1, "modified": 0, "deleted": 0}, "complete": True}


def session(tmp_path: Path, script: list[Any], console: ScriptedConsole, reload: Any = None,
            box: FakeBox | None = None, abort: threading.Event | None = None,
            idle_unload_s: float = 1200, cfg: Config | None = None,
            backend: Any = None) -> tuple[ChatFront, ChatLoop, SimpleNamespace]:
    cfg = cfg or Config()
    box = box or DiffBox()
    backend = backend or ChatBackend(script)
    toolbox = Toolbox(box, cfg.sandbox, tmp_path / "findings.jsonl", num_ctx=cfg.model.options["num_ctx"],
                      exclude=("finish",))
    def unload() -> str:
        backend.unload()
        return ""

    s = SimpleNamespace(cfg=cfg, backend=backend, toolbox=toolbox, log=Transcript(tmp_path / "t.jsonl", 10_000_000),
                        abort=abort or threading.Event(), abort_reason=lambda: "test alarm", sandbox=box,
                        run_dir=tmp_path, baseline=None, reload=reload or (lambda: None), unload=unload,
                        model_loaded=lambda: True, box_ends_at=time.monotonic() + 12 * 3600,
                        worst=lambda: {"min_free_ram_mb": 7000, "min_free_commit_mb": 30000})
    front = ChatFront(console, idle_unload_s=idle_unload_s)
    return front, front.make_loop(s), s


def test_a_session_with_commands_ends_cleanly(tmp_path: Path) -> None:
    console = ScriptedConsole("/help", "/status", "hello", "/diff", "/nope", "/clear", "/exit", "never sent")
    front, loop, s = session(tmp_path, [say("hi there")], console)
    result = front.converse(loop, s)
    assert result.reason == "chat_ended" and result.summary == "chat session, 1 message" and result.steps == 1
    shown = console.text
    for expected in ("Commands", "hi there", "There is no command /nope", "added 1, changed 0, deleted 0",
                     "context ", "New conversation"):
        assert expected in shown
    assert len(loop.messages) == 1 and console.items == ["never sent"]
    events = read_events(tmp_path / "t.jsonl")
    assert events[-1]["kind"] == "run_end" and events[-1]["reason"] == "chat_ended"


def test_the_end_of_the_input_ends_the_session(tmp_path: Path) -> None:
    front, loop, s = session(tmp_path, [], ScriptedConsole())
    assert front.converse(loop, s).reason == "chat_ended"


def test_an_idle_session_gives_the_gpu_back_and_loads_again_for_the_next_message(tmp_path: Path) -> None:
    reloads: list[int] = []

    def after_a_long_pause(idle: Any) -> str:
        assert idle(60.0) is False                 # a short pause changes nothing
        assert idle(5000.0) is True                # a long one unloads, and says so
        assert idle(6000.0) is False               # once
        return "back again"

    console = ScriptedConsole(after_a_long_pause, "/status", "/exit")
    front, loop, s = session(tmp_path, [say("welcome back")], console, reload=lambda: reloads.append(1))
    assert front.converse(loop, s).reason == "chat_ended"
    assert s.backend.unloads == 1 and reloads == [1]
    assert "The model is unloaded and the GPU is handed back" in console.text and "welcome back" in console.text
    assert [e["kind"] for e in read_events(tmp_path / "t.jsonl")][:2] == ["idle_unload", "user"]


def test_an_unload_that_did_not_free_the_gpu_is_said_so(tmp_path: Path) -> None:
    """Review E, findings 1 and 12: the first version said "the GPU is free" whatever had happened."""
    console = ScriptedConsole(lambda idle: (idle(5000.0), "/exit")[1])
    front, loop, s = session(tmp_path, [], console)
    s.unload = lambda: "the model is still on the GPU (11300 MiB in use)"
    assert front.converse(loop, s).reason == "chat_ended"
    assert "NOT handed back" in console.text and "11300 MiB" in console.text
    assert "is handed back" not in console.text


def test_the_session_ends_in_order_before_its_sandbox_does(tmp_path: Path) -> None:
    """Review E, finding 7: at the end of the box's life the workspace was lost without a word."""
    def an_hour_from_the_end(idle: Any) -> str:
        assert idle(1.0) is False
        return "one more thing"

    console = ScriptedConsole("first", an_hour_from_the_end, "never sent")
    front, loop, s = session(tmp_path, [say("done")], console)
    first = front._one_message
    def then_time_passes(*args: Any) -> Any:
        reply = first(*args)
        s.box_ends_at = time.monotonic() + 30 * 60          # less than one message's time limit is left
        return reply
    front._one_message = then_time_passes                   # type: ignore[method-assign]
    result = front.converse(loop, s)
    assert result.reason == "session_time_limit" and loop.requests == 1
    assert "so that the changes are saved" in console.text and "was not sent" in console.text
    assert console.items == ["never sent"]
    assert "can stay open until" in console.text


def test_a_reload_that_is_refused_for_memory_keeps_the_session(tmp_path: Path) -> None:
    tries: list[int] = []

    def reload() -> None:
        tries.append(1)
        if len(tries) == 1:
            raise PreflightError("only 9000 MB of RAM is free; loading the model needs 14500")

    console = ScriptedConsole(lambda idle: (idle(5000.0), "first try")[1], "second try", "/exit")
    front, loop, s = session(tmp_path, [say("loaded")], console, reload=reload)
    assert front.converse(loop, s).reason == "chat_ended"
    assert len(tries) == 2 and loop.requests == 1                 # the first message was never sent
    assert "was not loaded" in console.text and "only 9000 MB" in console.text


def test_a_reload_that_fails_ends_the_session(tmp_path: Path) -> None:
    def reload() -> None:
        raise BackendError("the model did not load in 4 tries")

    console = ScriptedConsole(lambda idle: (idle(5000.0), "hello")[1], "never sent")
    front, loop, s = session(tmp_path, [], console, reload=reload)
    assert front.converse(loop, s).reason.startswith("backend_error")


def test_an_alarm_during_a_turn_ends_the_session(tmp_path: Path) -> None:
    abort = threading.Event()
    box = FakeBox(on_call=lambda request: abort.set())
    console = ScriptedConsole("go", "never sent")
    front, loop, s = session(tmp_path, [turn(bash("a"), bash("b"))], console, box=box, abort=abort)
    result = front.converse(loop, s)
    assert result.reason.startswith("aborted") and console.items == ["never sent"]


def test_an_alarm_while_waiting_for_a_message_ends_the_session(tmp_path: Path) -> None:
    abort = threading.Event()
    abort.set()
    front, loop, s = session(tmp_path, [], ScriptedConsole("never sent"), abort=abort)
    assert front.converse(loop, s).reason == "aborted: test alarm"


def slow(result: Turn, seconds: float = 0.4) -> Any:
    def answer(messages: list[dict[str, Any]]) -> Turn:
        time.sleep(seconds)
        return result
    return answer


def test_esc_stops_the_turn_and_the_session_goes_on(tmp_path: Path) -> None:
    console = ScriptedConsole("do it", "thanks", "/exit", escape=lambda: True)
    front, loop, s = session(tmp_path, [slow(turn(bash("a"))), slow(say("fine"), 0.0)], console)
    front.converse(loop, s)
    assert ENDINGS["interrupted"] in console.text
    assert s.sandbox.requests == []                               # the command the model asked for never ran


def test_ctrl_c_seen_by_the_key_watcher_reaches_the_main_thread(tmp_path: Path) -> None:
    def ctrl_c() -> bool:
        raise KeyboardInterrupt

    console = ScriptedConsole("do it", escape=ctrl_c)
    front, loop, s = session(tmp_path, [slow(say("x"))], console)
    with pytest.raises(KeyboardInterrupt):
        front.converse(loop, s)


def test_diff_that_cannot_be_read_is_said_and_survived(tmp_path: Path) -> None:
    class Broken(FakeBox):
        def export_changes(self, baseline: Any, run_dir: Path) -> dict[str, Any]:
            raise SandboxError("the workspace could not be copied out")

    console = ScriptedConsole("/diff", "/exit")
    front, loop, s = session(tmp_path, [], console, box=Broken())
    assert front.converse(loop, s).reason == "chat_ended" and "could not be read" in console.text


# What review E found, and the regressions it showed no test would notice.
def test_a_line_that_starts_with_a_path_is_a_message_not_a_command(tmp_path: Path) -> None:
    assert command_of("/help") == "/help" and command_of("  /EXIT ") == "/exit" and command_of("/q") == "/q"
    assert command_of("/work/app.py fails, why?") == "" and command_of("/tmp/notes.md says what?") == ""
    # Review G, N7: a sentence is a message whatever its first word is.
    for sentence in ("/tmp has what in it?", "/work is empty, why?", "/fix the typo", "/help me with this",
                     "/exit, I am done", "hello /help", "/work/app.py"):
        assert command_of(sentence) == "", sentence
    assert command_of("/stauts") == "?"                       # one word that is no command: a slip, not a message
    console = ScriptedConsole("/work is empty, why?", "/stauts", "/exit")
    front, loop, s = session(tmp_path, [say("because of line 3")], console)
    front.converse(loop, s)
    assert loop.requests == 1 and "because of line 3" in console.text
    assert "There is no command /stauts" in console.text


def test_a_message_too_big_for_the_window_is_turned_away(tmp_path: Path) -> None:
    console = ScriptedConsole("x" * 400_000, "short one", "/exit")
    front, loop, s = session(tmp_path, [say("fine")], console)
    front.converse(loop, s)
    assert loop.requests == 1 and "was not sent" in console.text and "fine" in console.text
    assert s.backend.requests[0][-1]["content"] == "short one"   # and the session is as usable as before


def test_a_lost_box_ends_the_session_at_once(tmp_path: Path) -> None:
    console = ScriptedConsole("go", "never sent")
    front, loop, s = session(tmp_path, [turn(bash("a"))], console, box=FakeBox(explode_on="bash"))
    assert front.converse(loop, s).reason == "sandbox_lost" and console.items == ["never sent"]
    assert "The session cannot go on" in console.text


def test_the_time_limit_cuts_a_reply_that_is_still_being_written(tmp_path: Path) -> None:
    """Between two steps the loop looks at the clock itself. In the middle of one, only the key watcher can."""
    class Hanging(ChatBackend):
        def chat(self, messages: Any, tools: Any, abort: threading.Event | None = None, **kwargs: Any) -> Turn:
            if abort is not None and abort.wait(6.0):
                raise Aborted("stopped while writing")
            return say("the limit did not work")

    cfg = load_config(overrides={"budget": {"max_wall_s": 1}})
    console = ScriptedConsole("write for ever", "/exit")
    front, loop, s = session(tmp_path, [], console, cfg=cfg, backend=Hanging([]))
    started = time.monotonic()
    assert front.converse(loop, s).reason == "chat_ended"         # the turn ended, not the session
    assert 1.5 < time.monotonic() - started < 4.5
    assert ENDINGS["max_wall_time"] in console.text and "the limit did not work" not in console.text


def test_a_whole_session_through_the_real_screen_prints_no_escape_codes(tmp_path: Path) -> None:
    out = io.StringIO()
    console = LineConsole(out, io.StringIO("/help\nwhat changed?\n/status\n/diff\n/nope\n/exit\n"))
    script = [turn(bash("printf '\x1b[2J'")), say("see \x1b]0;title\x07 above")]
    box = DiffBox(answers={"bash": {"ok": True, "exit_code": 0, "output": "\x1b[2J\x9b0m", "timed_out": False,
                                    "duration_ms": 5}})
    front, loop, s = session(tmp_path, script, console, box=box)       # type: ignore[arg-type]
    assert front.converse(loop, s).reason == "chat_ended"
    shown = out.getvalue()
    assert "\x1b" not in shown and "\x07" not in shown and "\x9b" not in shown
    assert "\\x1b" in shown and "full patch" in shown and "Commands" in shown and "There is no command" in shown


def test_chat_main_says_how_the_session_ended_with_its_exit_code(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                 capsys: pytest.CaptureFixture[str]) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [])
    # Ctrl+C is one of the ways to leave: it is said on the screen at once, and it is not an error.
    assert chat_main(Config(), None, "t", console=ScriptedConsole(KeyboardInterrupt())) == 0
    printed = capsys.readouterr().out
    assert "ended: aborted: Ctrl+C" in printed and "Ctrl+C: stopping. The changes are saved" in printed

    # The session's own time limit is an orderly end too.
    with monkeypatch.context() as patch:
        patch.setattr("paddock.chat.ChatFront.box_lifetime_s", 3600 + 600 - 1)  # a box that is about to end
        assert chat_main(Config(), None, "t", console=ScriptedConsole("never sent")) == 0
        assert "ended: session_time_limit" in capsys.readouterr().out

    # Anything left behind by the tear-down is exit code 1, however the session ended.
    life = Lifecycle(monkeypatch, tmp_path, [], fail={"box.destroy": RuntimeError("docker is gone")})
    assert chat_main(Config(), None, "t", console=ScriptedConsole("/exit")) == 1
    assert "CLEAN-UP PROBLEMS" in capsys.readouterr().out

    # A time limit per message that leaves the session no time at all is refused before anything is started.
    long = load_config(overrides={"budget": {"max_wall_s": 12 * 3600}})
    life.log.clear()
    assert chat_main(long, None, "t", console=ScriptedConsole("/exit")) == 2 and life.log == []
    assert "not started: budget.max_wall_s" in capsys.readouterr().out

    def no_docker(cfg: Any) -> Any:
        raise PreflightError("docker is not running")

    monkeypatch.setattr(runner, "preflight", no_docker)
    assert chat_main(Config(), None, "t", console=ScriptedConsole("/exit")) == 2
    assert "not started: docker is not running" in capsys.readouterr().out


# ---- through the runner: the same set-up and tear-down as a run ---------------------------------------------
def test_chat_uses_the_set_up_and_tear_down_of_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [say("hello")])
    console = ScriptedConsole("hi", "/exit")
    result, run_dir = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and "hello" in console.text
    assert life.log == ["lock.acquire", "server.start", "load", "box.start", *TEARDOWN]
    summary = life.summary(run_dir)
    assert summary["reason"] == "chat_ended" and summary["teardown_problems"] == [] and summary["steps"] == 1


def test_ctrl_c_in_a_chat_tears_everything_down(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [])
    console = ScriptedConsole(KeyboardInterrupt())
    result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "aborted: Ctrl+C"
    assert life.log[-len(TEARDOWN_AFTER_STOP):] == TEARDOWN_AFTER_STOP


START = ["lock.acquire", "server.start", "load", "box.start"]
IDLE = ["unload", "gpu.check", "lock.release"]                    # the model first, the look at the GPU, the lock last


def chat_life(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, script: list[Any], still_loaded: bool = False,
              emptied: bool | None = True, busy_on: tuple[int, ...] = ()) -> Lifecycle:
    """`Lifecycle`, with a lock that knows whether it is held and a model server that can say what it holds."""
    life = Lifecycle(monkeypatch, tmp_path, script)
    log = life.log
    life.poll_at_load = []                                        # type: ignore[attr-defined]
    life.dogs = []                                                # type: ignore[attr-defined]
    life.locks = []                                               # type: ignore[attr-defined]
    life.baselines = []                                           # type: ignore[attr-defined]
    acquires: list[int] = []

    class Lock:
        def __init__(self, cfg: Any):
            self._held = False
            life.locks.append(self)                               # type: ignore[attr-defined]

        def acquire(self) -> None:
            acquires.append(1)
            if len(acquires) in busy_on:
                raise runner.GpuBusy("the GPU lock is held by another job")
            log.append("lock.acquire")
            self._held = True

        def held(self) -> bool:
            return self._held

        def release(self) -> None:
            log.append("lock.release")
            self._held = False

    class Backend(MockBackend):
        def __init__(self, cfg: Any):
            super().__init__(script)

        def load(self) -> None:
            log.append("load")
            life.poll_at_load.append(life.dogs[-1].poll_s)        # type: ignore[attr-defined]

        def unload(self) -> None:
            log.append("unload")

        def loaded(self) -> list[dict[str, Any]]:
            return [{"name": Config().model.model}] if still_loaded else []

    class Dog(runner.Watchdog):                                   # type: ignore[misc, name-defined]
        def __init__(self, *args: Any, **kwargs: Any):
            super().__init__(*args, **kwargs)
            life.dogs.append(self)                                # type: ignore[attr-defined]

    monkeypatch.setattr(runner, "GpuLock", Lock)
    monkeypatch.setattr(runner, "OllamaBackend", Backend)
    monkeypatch.setattr(runner, "Watchdog", Dog)
    monkeypatch.setattr(runner, "wait_for_gpu_to_empty", lambda baseline: (
        log.append("gpu.check"), life.baselines.append(baseline),                       # type: ignore[attr-defined]
        {"emptied": emptied, "vram_after_mb": 11300.0})[2])
    return life


def test_an_idle_chat_hands_the_gpu_lock_back_and_a_reload_checks_all_a_start_checks(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review E, findings 1 and 3: the lock was kept for up to 12 hours, and the reload looked at memory only."""
    life = chat_life(monkeypatch, tmp_path, [say("back")])
    checks: list[str] = []
    monkeypatch.setattr(runner, "refuse_if_gpu_in_use", lambda cfg: checks.append("your Ollama"))
    monkeypatch.setattr(runner, "refuse_if_gpu_memory_taken", lambda cfg: checks.append("GPU memory"))
    monkeypatch.setattr(runner, "refuse_if_memory_short", lambda cfg: (
        checks.append("memory"), {"free_ram_mb": 20000, "free_disk_gb": 90.0, "vram_used_mb": 900.0})[1])

    def a_long_pause(idle: Any) -> str:
        idle(5000.0)
        threading.Event().wait(0.7)        # long enough for the watchdog to look at the lock while it is not held
        return "hello"

    cfg = load_config(overrides={"guard": {"poll_s": 0.1}})
    console = ScriptedConsole(a_long_pause, "/exit")
    result, run_dir = runner.run_task(cfg, "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and "is handed back, lock included" in console.text
    assert life.log == [*START, *IDLE, "lock.acquire", "load", *TEARDOWN]
    assert checks == ["your Ollama", "GPU memory", "memory"] * 2  # with the lock at the start, and again for the reload
    summary = life.summary(run_dir)
    assert summary["watchdog_alarm"] == "" and summary["teardown_problems"] == []     # a lock given back is not a lost lock
    assert life.poll_at_load == [0.25, 0.25] and life.dogs[-1].poll_s == 0.1           # type: ignore[attr-defined]


def test_a_chat_that_ends_while_idle_does_not_wait_for_a_gpu_it_gave_back(tmp_path: Path,
                                                                          monkeypatch: pytest.MonkeyPatch) -> None:
    life = chat_life(monkeypatch, tmp_path, [])
    console = ScriptedConsole(lambda idle: (idle(5000.0), "/exit")[1])
    result, run_dir = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended"
    # No "unload" and no "gpu.check" at the end: the card may be the other agent's by now, and the
    # lock is not ours any more (review G, N15).
    assert life.log == [*START, *IDLE, "export", "box.destroy", "server.stop", "lock.release"]
    assert life.summary(run_dir)["teardown_problems"] == []


def test_the_lock_is_kept_when_the_gpu_was_not_seen_to_empty(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for emptied in (False, None):
        life = chat_life(monkeypatch, tmp_path / str(emptied), [say("still here")], still_loaded=True,
                         emptied=emptied)
        console = ScriptedConsole(lambda idle: (idle(5000.0), "hello")[1], "/exit")
        result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
        assert result.reason == "chat_ended" and "NOT handed back" in console.text
        # The lock is not released, and the model that never left is not loaded a second time.
        assert life.log == [*START, "unload", "gpu.check", *TEARDOWN]
        assert "still here" in console.text


def test_a_message_while_another_job_holds_the_gpu_is_not_sent_and_the_session_stays(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = chat_life(monkeypatch, tmp_path, [say("now it works")], busy_on=(2,))
    console = ScriptedConsole(lambda idle: (idle(5000.0), "first try")[1], "second try", "/exit")
    result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and result.summary == "chat session, 1 message"
    assert "held by another job" in console.text and "was not sent" in console.text and "now it works" in console.text
    assert life.log == [*START, *IDLE, "lock.acquire", "load", *TEARDOWN]


def test_a_reload_refused_after_the_lock_was_taken_gives_the_lock_back(tmp_path: Path,
                                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    life = chat_life(monkeypatch, tmp_path, [say("loaded")])
    looks: list[int] = []

    def gpu_memory(cfg: Any) -> None:
        looks.append(1)
        if len(looks) == 2:                                       # the first look is the start's; the second the reload's
            raise PreflightError("only 900 MiB of GPU memory is free (need 8000): something else is using the GPU")

    monkeypatch.setattr(runner, "refuse_if_gpu_memory_taken", gpu_memory)
    console = ScriptedConsole(lambda idle: (idle(5000.0), "first try")[1], "second try", "/exit")
    result, run_dir = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and "something else is using the GPU" in console.text
    assert life.log == [*START, *IDLE, "lock.acquire", "lock.release", "lock.acquire", "load", *TEARDOWN]
    assert life.summary(run_dir)["watchdog_alarm"] == ""


def test_a_chat_has_no_run_deadline_and_a_long_lived_box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Lifecycle(monkeypatch, tmp_path, [])
    lifetimes: list[int] = []
    real_box = runner.DockerSandbox

    class Box(real_box):                                          # type: ignore[misc, valid-type]
        def __init__(self, cfg: Any, name: str, lifetime_s: int = 0):
            lifetimes.append(lifetime_s)
            super().__init__(cfg, name, lifetime_s)

    monkeypatch.setattr(runner, "DockerSandbox", Box)
    seen: list[Any] = []

    class Front(ChatFront):
        def converse(self, loop: Any, s: Any) -> Any:
            seen.append((s.watchdog_deadline(), [t["function"]["name"] for t in s.toolbox.specs]))
            return super().converse(loop, s)

    runner.run_task(Config(), "(chat session)", echo=False, front=Front(ScriptedConsole()))
    assert lifetimes == [12 * 3600]
    assert seen[0][0] is None and "finish" not in seen[0][1]
    runner.run_task(Config(), "task", echo=False)                 # and a run is as it was
    assert lifetimes[1] == Config().budget.max_wall_s + 900


def test_chat_main_keeps_the_model_loaded_and_reports_the_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              capsys: pytest.CaptureFixture[str]) -> None:
    Lifecycle(monkeypatch, tmp_path, [say("hello")])
    code = chat_main(Config(), None, "t", think="low", console=ScriptedConsole("hi", "/exit"))
    assert code == 0
    printed = capsys.readouterr().out
    assert "ended: chat_ended" in printed and "turns=1" in printed
    run_dir = next((tmp_path / "runs").iterdir())
    start = next(e for e in read_events(run_dir / "transcript.jsonl") if e["kind"] == "run_start")
    assert start["config"]["model"]["keep_alive"] == KEEP_ALIVE and start["config"]["model"]["think"] == "low"


def test_the_command_line_has_chat(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[tuple[Any, ...]] = []
    monkeypatch.setattr("paddock.chat.chat_main",
                        lambda cfg, project, label, show_thinking, think, idle_unload_s: (calls.append(
                            (project, label, show_thinking, think, idle_unload_s)), 0)[1])
    assert cli_main(["chat"]) == 0
    assert cli_main(["chat", "--project", str(tmp_path), "--label", "x", "--hide-thinking", "--think", "off",
                     "--idle-minutes", "0.5"]) == 0
    assert calls == [(None, "chat", True, None, 1200.0), (tmp_path, "x", False, False, 30.0)]


def test_idle_minutes_zero_never_unloads(tmp_path: Path) -> None:
    console = ScriptedConsole(lambda idle: (idle(999_999.0), "still here")[1], "/exit")
    front, loop, s = session(tmp_path, [say("yes")], console, idle_unload_s=0)
    assert front.converse(loop, s).reason == "chat_ended"
    assert s.backend.unloads == 0 and "unload" not in console.text


def test_a_stop_while_the_model_is_loaded_again_ends_the_session(tmp_path: Path) -> None:
    """The STOP file or an alarm during the reload: the session ends, and the message is not sent."""
    def stopped() -> None:
        raise runner.LoadStopped("while the model was loading")

    console = ScriptedConsole(lambda idle: (idle(5000.0), "hello")[1], "never read")
    front, loop, s = session(tmp_path, [], console, reload=stopped)
    result = front.converse(loop, s)
    assert result.reason == "aborted: test alarm" and loop.requests == 0
    assert console.items == ["never read"]
    assert read_events(tmp_path / "t.jsonl")[-1]["reason"] == "aborted: test alarm"


def test_a_model_server_that_cannot_load_again_ends_the_session(tmp_path: Path) -> None:
    def broken() -> None:
        raise BackendError("the model did not load in 2 tries: CUDA error")

    console = ScriptedConsole(lambda idle: (idle(5000.0), "hello")[1], "never read")
    front, loop, s = session(tmp_path, [], console, reload=broken)
    result = front.converse(loop, s)
    assert result.reason.startswith("backend_error: the model did not load") and loop.requests == 0
    assert "could not be loaded again" in console.text and console.items == ["never read"]


def test_a_person_at_a_terminal_gets_the_key_reader_and_a_pipe_the_line_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    from paddock import console as console_module

    class Stdin:
        def __init__(self, tty: bool):
            self._tty = tty

        def isatty(self) -> bool:
            return self._tty

    made: list[str] = []
    monkeypatch.setattr(console_module, "KeyConsole", lambda: made.append("keys"))
    monkeypatch.setattr(console_module, "LineConsole", lambda: made.append("lines"))
    for platform, stdin in (("win32", Stdin(True)), ("win32", Stdin(False)), ("win32", None), ("linux", Stdin(True))):
        # The module's own view of `sys`, so that the real one stays as it is for pytest.
        monkeypatch.setattr(console_module, "sys", SimpleNamespace(platform=platform, stdin=stdin))
        console_module.make_console()
    assert made == ["keys", "lines", "lines", "lines"]


def test_an_alarm_still_cuts_a_running_command_when_the_keyboard_cannot_be_read(tmp_path: Path) -> None:
    """The thread that looks for Esc is also the one that passes a watchdog alarm on to a running command."""
    abort = threading.Event()
    seen_by_the_command: list[bool] = []

    class SlowBox(FakeBox):
        def call(self, request: dict[str, Any], timeout_s: float,
                 abort: threading.Event | None = None) -> dict[str, Any]:
            seen_by_the_command.append(bool(abort is not None and abort.wait(3.0)))
            return {"ok": False, "error": "stopped"}

    def broken_keyboard() -> bool:
        raise OSError("no console")

    threading.Timer(0.3, abort.set).start()
    console = ScriptedConsole("go", "never sent", escape=broken_keyboard)
    front, loop, s = session(tmp_path, [turn(bash("sleep 600"))], console, box=SlowBox(), abort=abort)
    started = time.monotonic()
    result = front.converse(loop, s)
    assert result.reason.startswith("aborted") and seen_by_the_command == [True]
    assert time.monotonic() - started < 2.5
