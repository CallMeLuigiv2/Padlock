"""What review H found in the fixes after review G (docs/reviews/review-H-after-g.md): one test per finding
that code can show, and one per change to the code that the reviewer found no test would notice."""
from __future__ import annotations

import _thread
import io
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from paddock import gpulock, runner, sandbox, server
from paddock.chat import ChatFront, chat_main
from paddock.config import Config, load_config
from paddock.runner import full_model_name, is_model
from paddock.runner import refuse_if_gpu_in_use as real_refuse_if_gpu_in_use   # the tests' helpers replace it
from test_chat import FakeBox, ScriptedConsole, bash, chat_life, make_chat, say, session, turn
from test_review import Lifecycle


# ---- F1: a model name without a tag -------------------------------------------------------------------------
def test_a_model_name_is_compared_the_way_ollama_lists_it() -> None:
    assert full_model_name("qwen3") == "qwen3:latest"
    assert full_model_name("Org/Qwen4-35B:Mix-31g") == "org/qwen4-35b:mix-31g"
    assert full_model_name("localhost:5000/library/qwen3") == "localhost:5000/library/qwen3:latest"
    assert is_model({"name": "qwen3:latest"}, "qwen3")
    assert is_model({"name": "something else", "model": "qwen3:latest"}, "QWEN3")
    assert not is_model({"name": "qwen3:14b"}, "qwen3") and not is_model({}, "qwen3")


def test_a_model_without_a_tag_can_be_chatted_with(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the runner's own `model_loaded`, not a stand-in. Every message was refused or loaded the model again."""
    life = chat_life(monkeypatch, tmp_path, [say("one"), say("two")])
    monkeypatch.setattr(runner.OllamaBackend, "loaded",
                        lambda self: [{"name": "qwen3:latest", "model": "qwen3:latest"}])
    cfg = load_config(overrides={"model": {"model": "qwen3"}})
    console = ScriptedConsole("hello", "again", "/exit")
    result, _ = runner.run_task(cfg, "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and "was not sent" not in console.text
    assert "one" in console.text and "two" in console.text
    assert life.log.count("load") == 1                    # at the start, and never "again"
    assert "loading the model" not in console.text        # the question before each message was answered "yes"


def test_a_model_that_is_gone_is_noticed_by_the_runners_own_question(tmp_path: Path,
                                                                    monkeypatch: pytest.MonkeyPatch) -> None:
    life = chat_life(monkeypatch, tmp_path, [say("one")])     # this fake server lists no model at all
    console = ScriptedConsole("hello", "/exit")
    result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and life.log.count("load") == 2 and "loading the model" in console.text


def test_your_own_ollama_with_the_same_model_under_its_listed_name_is_not_a_conflict(
        monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = load_config(overrides={"model": {"model": "qwen3", "own_server": False}})
    monkeypatch.setattr(runner, "models_in_tray", lambda cfg: ["qwen3:latest"])
    real_refuse_if_gpu_in_use(cfg)                         # the same model: fine
    monkeypatch.setattr(runner, "models_in_tray", lambda cfg: ["qwen3:latest", "llama3:8b"])
    with pytest.raises(runner.PreflightError, match="llama3:8b"):
        real_refuse_if_gpu_in_use(cfg)


# ---- F2, F3: Ctrl+C, pressed twice ---------------------------------------------------------------------------
def test_a_second_ctrl_c_while_the_first_is_being_answered_changes_nothing(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [KeyboardInterrupt()])
    real_print = print

    def impatient(*args: Any, **kwargs: Any) -> None:
        if args and "Ctrl+C: stopping" in str(args[0]):
            signal.raise_signal(signal.SIGINT)             # the second press, in the middle of the first one's line
        real_print(*args, **kwargs)

    monkeypatch.setattr("builtins.print", impatient)
    before = signal.getsignal(signal.SIGINT)
    try:
        result, run_dir = runner.run_task(Config(), "task")
    except KeyboardInterrupt:              # caught here: pytest would take it for a Ctrl+C of its own and stop
        pytest.fail("the second Ctrl+C came out of run_task as an exception")
    assert result.reason == "aborted: Ctrl+C" and life.summary(run_dir)["teardown_problems"] == []
    out = capsys.readouterr().out
    assert "up to about ten minutes" in out and "Closing the window" in out
    assert "Ctrl+C seen. The clean-up goes on" in out
    assert out.index("clean-up: save changes") < out.index("clean-up: destroy sandbox") < out.index(
        "clean-up: release GPU lock")
    assert signal.getsignal(signal.SIGINT) is before


# ---- F4: a session that never began --------------------------------------------------------------------------
def test_ctrl_c_while_the_model_is_still_loading_is_not_a_session_that_ended_as_asked(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    Lifecycle(monkeypatch, tmp_path, [], fail={"load": KeyboardInterrupt()})
    assert chat_main(Config(), None, "t", console=ScriptedConsole("/exit")) == 2


# ---- F5: a sentence that starts with a command ---------------------------------------------------------------
def test_a_sentence_that_starts_with_a_command_goes_to_the_model_and_the_screen_says_so(tmp_path: Path) -> None:
    console = ScriptedConsole("/exit now", "/work is empty, why?", "/exit")
    front, loop, s = session(tmp_path, [say("still here"), say("it is")], console)
    assert front.converse(loop, s).reason == "chat_ended" and loop.requests == 2
    assert console.text.count("sent to the model as a message") == 1 and "/exit on a line of its own" in console.text


# ---- F7: waiting for the GPU lock ----------------------------------------------------------------------------
class Helper:
    """Stands in for the WSL process that holds the lock."""
    stdin, stderr = io.BytesIO(), io.BytesIO()

    def __init__(self, answer: bytes = b"LOCKED\n", after_s: float = 0.0):
        self.dead, self.killed = False, False
        helper = self

        class Out:
            def readline(self) -> bytes:
                time.sleep(after_s)
                return b"" if helper.killed else answer

        self.stdout = Out()

    def poll(self) -> int | None:
        return 1 if self.dead or self.killed else None

    def wait(self, timeout: float | None = None) -> int:
        return 0

    def kill(self) -> None:
        self.killed = True


def a_lock(monkeypatch: pytest.MonkeyPatch, helper: Helper, wait_s: int = 0) -> gpulock.GpuLock:
    monkeypatch.setattr(subprocess, "Popen", lambda args, **kwargs: helper)
    monkeypatch.setattr(gpulock, "tie_to_parent", lambda proc: "the job")
    cfg = load_config(overrides={"guard": {"gpu_lock_wait_s": wait_s}})
    return gpulock.GpuLock(cfg.guard)


def test_ctrl_c_ends_a_wait_for_the_gpu_lock_that_has_no_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    lock = a_lock(monkeypatch, Helper(b"BUSY\n", after_s=4.0), wait_s=-1)      # -1: wait for as long as it takes
    threading.Timer(0.3, _thread.interrupt_main).start()
    started = time.monotonic()
    with pytest.raises(KeyboardInterrupt):
        lock.acquire()                    # with one long join this came back only when the helper answered
    assert time.monotonic() - started < 2.0 and not lock.held()


def test_a_lock_whose_helper_died_is_not_held(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real `held()`. If it stopped looking at the helper, "the GPU lock was lost" could never be raised."""
    helper = Helper()
    lock = a_lock(monkeypatch, helper)
    lock.acquire()
    assert lock.held()
    helper.dead = True
    assert not lock.held()


def test_releasing_the_lock_ends_the_job_that_ties_the_helper_to_the_harness(monkeypatch: pytest.MonkeyPatch) -> None:
    ended: list[Any] = []
    monkeypatch.setattr(gpulock, "end_job", ended.append)
    lock = a_lock(monkeypatch, Helper())
    lock.acquire()
    lock.release()
    assert ended == ["the job"] and not lock.held()


# ---- N8 of review G, half of it: both signs are needed before the lock goes ---------------------------------
@pytest.mark.parametrize("emptied", [False, None])
def test_the_lock_is_kept_while_the_gpu_memory_was_not_seen_to_come_back(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, emptied: bool | None) -> None:
    """The server says "nothing loaded" and the GPU reading says otherwise (False), or gives no verdict (None)."""
    life = chat_life(monkeypatch, tmp_path, [], still_loaded=False, emptied=emptied)
    console = ScriptedConsole(lambda idle: (idle(5000.0), "/exit")[1])
    result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and "NOT handed back" in console.text
    assert "MiB of GPU memory are still in use after the unload, so the GPU lock is kept" in console.text
    assert life.log.count("lock.release") == 1 and life.log[-1] == "lock.release"      # the tear-down's, at the end


# ---- what no test pinned --------------------------------------------------------------------------------------
def test_the_private_model_server_is_left_within_reach_of_ctrl_c_on_purpose() -> None:
    """Shielding it like the other helpers would make Ctrl+C seem dead while the model's first word is awaited."""
    source = Path(server.__file__).read_text(encoding="utf-8")
    assert source.count("creationflags=") == 1 and "stdin=subprocess.DEVNULL, creationflags=0)" in source


def test_the_box_reaper_has_a_console_of_its_own() -> None:
    source = Path(sandbox.__file__).read_text(encoding="utf-8")
    assert "flags = OWN_CONSOLE" in source and "stderr=subprocess.DEVNULL, creationflags=flags)" in source


def test_the_faster_settings_are_the_defaults_and_one_file_goes_back() -> None:
    """Lab notebook, E13. Changing these changes what the model writes: not to be done in passing."""
    options = Config().model.options
    assert options["draft_num_predict"] == 2 and options["num_batch"] == 1024
    shipped = load_config(Path(runner.__file__).parents[1] / "configs" / "shipped.toml").model.options
    assert shipped["draft_num_predict"] == 4 and shipped["num_batch"] == 512


def test_a_call_that_failed_for_a_reason_of_its_own_keeps_its_error_when_esc_is_pressed(tmp_path: Path) -> None:
    stop = threading.Event()
    box = FakeBox(answers={"bash": {"ok": False, "error": "no such file: /work/missing.py"}},
                  on_call=lambda request: stop.set())
    loop, _, _, _ = make_chat(tmp_path, [turn(bash("cat /work/missing.py"))], box=box)
    assert loop.ask("show it", stop).ended == "interrupted"
    results = [m["content"] for m in loop.messages if m["role"] == "tool"]
    assert len(results) == 1 and "no such file" in results[0] and "interrupted" not in results[0]


# ---- a fault in these two must fail, not hang the whole test run ---------------------------------------------
def test_a_session_at_the_prompt_ends_at_its_time_and_a_fault_there_cannot_hang(tmp_path: Path) -> None:
    class NoKeys:
        def kbhit(self) -> bool:
            return False

        def getwch(self) -> str:
            raise AssertionError("nothing was typed")

    from paddock.console import KeyConsole
    front, loop, s = session(tmp_path, [], KeyConsole(io.StringIO(), NoKeys()))      # type: ignore[arg-type]
    s.box_ends_at = time.monotonic() + s.cfg.budget.max_wall_s + 600 + 0.3
    threading.Timer(4.0, s.abort.set).start()          # the way out if the session does not end by itself
    assert front.converse(loop, s).reason == "session_time_limit"
