"""What review G found in the fixes to chat mode (docs/reviews/review-G-chat-fixes.md), one test per finding
that code can show, and one per mutation of the code that the reviewer found no test would notice."""
from __future__ import annotations

import io
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from paddock import gpulock, runner, sandbox, watchdog
from paddock.backend import Turn
from paddock.chat import ChatFront, chat_main, compact_chat
from paddock.config import Config, load_config
from paddock.console import KeyConsole, LineConsole
from paddock.loop import message_chars
from paddock.transcript import read_events
from paddock.winjob import NO_CTRL_C, OWN_CONSOLE
from test_chat import ScriptedConsole, chat_life, make_chat, say, session
from test_review import DONE, Lifecycle


# ---- N1: two big messages in a row ------------------------------------------------------------------------
def test_an_older_exchange_goes_even_when_it_is_recent_if_nothing_else_makes_room() -> None:
    first = {"role": "user", "content": "A " + "x" * 9000}
    second = {"role": "user", "content": "B " + "x" * 9000}
    messages = [{"role": "system", "content": "s"}, first, {"role": "assistant", "content": "answer A"}, second]
    # A protected tail big enough to hold the last answer AND the new request: the case that wedged.
    stats = compact_chat(messages, [first, second], target_chars=12_000, protect_chars=9500)
    assert [m["content"][:1] for m in messages] == ["s", "B"] and stats["exchanges_deleted"] == 1
    # And when it fits, a recent exchange stays.
    messages = [{"role": "system", "content": "s"}, first, {"role": "assistant", "content": "answer A"}, second]
    assert compact_chat(messages, [first, second], target_chars=30_000, protect_chars=9500)["exchanges_deleted"] == 0


def test_two_big_messages_in_a_row_do_not_wedge_the_conversation(tmp_path: Path) -> None:
    cfg = load_config(overrides={"model": {"options": {"num_ctx": 16384}}})

    def counted(reply: Turn) -> Any:
        """A fake server whose token count follows the real size of what it was sent."""
        def answer(messages: list[dict[str, Any]]) -> Turn:
            reply.metrics.prompt_tokens = int(sum(message_chars(m) for m in messages) / 3.5)
            return reply
        return answer

    loop, backend, _, _ = make_chat(tmp_path, [counted(say("answer A")), counted(say("answer B")),
                                               counted(say("answer C"))], cfg=cfg)
    big = "x" * int(0.49 * 16384 * loop._chars_per_token)        # just under what one message may be
    assert loop.too_long("A " + big) == 0
    stop = threading.Event()
    assert loop.ask("A " + big, stop).ended == "answered"
    assert loop.ask("B " + big, stop).ended == "answered"         # was "context_full", without one call to the model
    assert loop.ask("a short question", stop).ended == "answered"
    assert len(backend.requests) == 3
    assert not any(m["content"].startswith("A ") for m in backend.requests[1] if m["role"] == "user")


# ---- N2: a model that left the server by itself -----------------------------------------------------------
def test_a_model_that_left_by_itself_is_loaded_again_through_the_checks(tmp_path: Path) -> None:
    reloads: list[int] = []
    console = ScriptedConsole("hello", "again", "/exit")
    front, loop, s = session(tmp_path, [say("one"), say("two")], console, reload=lambda: reloads.append(1))
    there = iter([False, True])
    s.model_loaded = lambda: next(there)
    assert front.converse(loop, s).reason == "chat_ended"
    assert reloads == [1] and console.text.count("loading the model") == 1 and loop.requests == 2


def test_chat_changes_the_settings_of_its_own_server_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def started_with(cfg: Config, name: str) -> dict[str, Any]:
        Lifecycle(monkeypatch, tmp_path / name, [])
        assert chat_main(cfg, None, "t", console=ScriptedConsole("/exit")) == 0
        run_dir = next((tmp_path / name / "runs").iterdir())
        start = next(e for e in read_events(run_dir / "transcript.jsonl") if e["kind"] == "run_start")
        return start["config"]["model"]

    ours = started_with(Config(), "ours")
    # N4: the server's prompt cache is off in a chat (lab notebook, E12).
    assert ours["keep_alive"] == "24h" and ours["server_env"] == {"LLAMA_ARG_CACHE_RAM": "0"}
    chosen = started_with(load_config(overrides={"model": {"server_env": {"LLAMA_ARG_CACHE_RAM": "2048"}}}), "chosen")
    assert chosen["server_env"] == {"LLAMA_ARG_CACHE_RAM": "2048"}          # what the config file says wins
    theirs = started_with(load_config(overrides={"model": {"own_server": False}}), "theirs")
    assert theirs["keep_alive"] == "10m" and theirs["server_env"] == {}


# ---- N3 and finding 6 of review E: Ctrl+C and the helper programs ----------------------------------------
def test_the_helper_programs_are_started_out_of_reach_of_ctrl_c(monkeypatch: pytest.MonkeyPatch,
                                                                tmp_path: Path) -> None:
    """Measured on a real console (lab notebook, E14). These only pin the decision, so that nobody removes a flag."""
    assert NO_CTRL_C == subprocess.CREATE_NEW_PROCESS_GROUP
    assert OWN_CONSOLE == subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    seen: dict[str, int] = {}
    real_popen, real_run = subprocess.Popen, subprocess.run

    class Helper:
        """Stands in for the WSL lock helper: says LOCKED, then lives until it is told to go."""
        stdin, stderr = io.BytesIO(), io.BytesIO()

        def __init__(self) -> None:
            self.stdout = io.BytesIO(b"LOCKED\n")

        def poll(self) -> None:
            return None

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def kill(self) -> None:
            pass

    def popen(args: Any, **kwargs: Any) -> Any:
        name = "lock" if args[0] == "wsl.exe" else "box"
        seen[name] = kwargs.get("creationflags", 0)
        return Helper() if name == "lock" else real_popen(args, **kwargs)

    def run(args: Any, **kwargs: Any) -> Any:
        seen["nvidia-smi" if args[0] == "nvidia-smi" else "docker"] = kwargs.get("creationflags", 0)
        return real_run([os.sys.executable, "-c", "print('1, 2, 3, 4')"], **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(gpulock, "tie_to_parent", lambda proc: None)
    lock = gpulock.GpuLock(Config().guard)
    lock.acquire()
    assert lock.held()
    lock.release()
    assert sandbox._run_bounded([os.sys.executable, "-c", "print(7)"], None, 30.0, 100)[1].strip() == b"7"
    sandbox._docker_cli(["docker", "version"])
    assert seen == {"lock": OWN_CONSOLE, "box": NO_CTRL_C, "docker": NO_CTRL_C}
    source = Path(sandbox.__file__).read_text(encoding="utf-8")
    assert source.count("creationflags=NO_CTRL_C") == 3            # tool calls, the copy out of the box, short commands
    # The GPU reading is replaced by a fixed one in every test (conftest.py), so its flag is read from the source.
    assert "creationflags=NO_CTRL_C" in Path(watchdog.__file__).read_text(encoding="utf-8")


def test_ctrl_c_does_not_cut_the_tear_down_and_works_again_after_it(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    life = Lifecycle(monkeypatch, tmp_path, [DONE])

    def ctrl_c_while_waiting_for_the_gpu(baseline: float) -> dict[str, Any]:
        signal.raise_signal(signal.SIGINT)          # a real SIGINT, delivered to this (the main) thread
        life.log.append("gpu.check")
        return {"emptied": True}

    monkeypatch.setattr(runner, "wait_for_gpu_to_empty", ctrl_c_while_waiting_for_the_gpu)
    before = signal.getsignal(signal.SIGINT)
    result, run_dir = runner.run_task(Config(), "task")
    assert result.reason == "finished" and life.summary(run_dir)["teardown_problems"] == []
    assert life.log[-2:] == ["gpu.check", "lock.release"]         # the step it arrived in, and the one after it
    assert signal.getsignal(signal.SIGINT) is before
    assert "Ctrl+C was pressed during the clean-up" in capsys.readouterr().out


def test_a_ctrl_c_during_one_tear_down_still_stops_a_campaign_of_runs(tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """The evals run one attempt after another. A press that lands in a tear-down must not be thrown away."""
    life = Lifecycle(monkeypatch, tmp_path, [DONE])
    monkeypatch.setattr(runner, "wait_for_gpu_to_empty",
                        lambda baseline: (signal.raise_signal(signal.SIGINT), {"emptied": True})[1])
    with pytest.raises(KeyboardInterrupt):
        runner.run_task(Config(), "task", echo=False, after=lambda box, run_dir, result: {})
    run_dir = next((tmp_path / "runs").iterdir())
    assert life.summary(run_dir)["teardown_problems"] == [] and life.log[-1] == "lock.release"


def test_ctrl_c_is_answered_on_the_screen_before_the_tear_down(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                               capsys: pytest.CaptureFixture[str]) -> None:
    Lifecycle(monkeypatch, tmp_path, [KeyboardInterrupt()])
    result, _ = runner.run_task(Config(), "task")
    assert result.reason == "aborted: Ctrl+C"
    assert "Ctrl+C: stopping. The changes are saved" in capsys.readouterr().out


# ---- N5 and mutation M3: a session that sits at the prompt when its box is about to end -------------------
def test_a_session_left_at_the_prompt_ends_before_its_sandbox_does(tmp_path: Path) -> None:
    class NoKeys:
        def kbhit(self) -> bool:
            return False

        def getwch(self) -> str:
            raise AssertionError("nothing was typed")

    out = io.StringIO()
    front, loop, s = session(tmp_path, [], KeyConsole(out, NoKeys()))          # type: ignore[arg-type]
    s.box_ends_at = time.monotonic() + s.cfg.budget.max_wall_s + 600 + 0.4       # 0.4 s of session left
    started = time.monotonic()
    result = front.converse(loop, s)
    assert result.reason == "session_time_limit" and 0.3 < time.monotonic() - started < 3.0
    assert "so that the changes are saved" in out.getvalue() and "was not sent" not in out.getvalue()


def test_the_same_with_a_pipe_that_stays_open(tmp_path: Path) -> None:
    read_end, write_end = os.pipe()
    try:
        with os.fdopen(read_end, "r", encoding="utf-8") as source:
            front, loop, s = session(tmp_path, [], LineConsole(io.StringIO(), source))   # type: ignore[arg-type]
            s.box_ends_at = time.monotonic() + s.cfg.budget.max_wall_s + 600 + 0.4
            started = time.monotonic()
            assert front.converse(loop, s).reason == "session_time_limit"
            assert time.monotonic() - started < 3.0
            os.write(write_end, b"late\n")           # lets the helper thread finish, so the pipe can be closed
            os.close(write_end)
            write_end = -1
            time.sleep(0.2)
    finally:
        if write_end != -1:
            os.close(write_end)


def test_a_piped_session_idles_too(tmp_path: Path) -> None:
    read_end, write_end = os.pipe()
    try:
        with os.fdopen(read_end, "r", encoding="utf-8") as source:
            front, loop, s = session(tmp_path, [], LineConsole(io.StringIO(), source),     # type: ignore[arg-type]
                                     idle_unload_s=0.3)
            threading.Timer(0.9, lambda: os.write(write_end, b"/exit\n")).start()
            assert front.converse(loop, s).reason == "chat_ended" and s.backend.unloads == 1
            os.close(write_end)
            write_end = -1
            time.sleep(0.2)
    finally:
        if write_end != -1:
            os.close(write_end)


# ---- N6: the letter that looks like an arrow key ----------------------------------------------------------
def test_a_letter_is_never_lost_when_the_console_cannot_say_what_a_key_was() -> None:
    class Keys:
        def __init__(self, *keys: str):
            self.queue = list(keys)

        def kbhit(self) -> bool:
            return bool(self.queue)

        def getwch(self) -> str:
            return self.queue.pop(0)

    # No `next_is_text` at all: the question has no answer. "caf\xe0" and its Enter both arrive.
    console = KeyConsole(io.StringIO(), Keys("c", "a", "f", "\xe0", "\r"))
    assert console.read_message("you> ", threading.Event()) == "caf\xe0"


# ---- N8, N10: an idle hand-back that goes wrong ------------------------------------------------------------
def test_the_lock_is_kept_while_the_model_server_still_lists_the_model(tmp_path: Path,
                                                                      monkeypatch: pytest.MonkeyPatch) -> None:
    """The GPU reading says "empty" (a game that ran at the start has closed), the server says "loaded"."""
    life = chat_life(monkeypatch, tmp_path, [], still_loaded=True, emptied=True)
    console = ScriptedConsole(lambda idle: (idle(5000.0), "/status")[1], "/exit")
    result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended" and "still lists" in console.text and "NOT handed back" in console.text
    assert "asked to unload, but the GPU was not handed back" in console.text        # what /status says
    assert life.log.count("lock.release") == 1                                       # only the tear-down's


def test_a_hand_back_or_a_reload_that_blows_up_does_not_end_the_session(tmp_path: Path) -> None:
    def no_wsl() -> None:
        raise OSError("wsl.exe could not be started")

    console = ScriptedConsole(lambda idle: (idle(5000.0), "first try")[1], "second try", "/exit")
    front, loop, s = session(tmp_path, [say("fine")], console)
    s.unload = no_wsl
    tries: list[int] = []
    s.reload = lambda: (tries.append(1), no_wsl() if len(tries) == 1 else None)[1]
    assert front.converse(loop, s).reason == "chat_ended"
    assert "NOT handed back: OSError" in console.text and "was not sent" in console.text
    assert loop.requests == 1 and "fine" in console.text and tries == [1, 1]


# ---- mutations M1 and M2: what the reload has to put back ---------------------------------------------------
def test_a_lock_lost_after_a_reload_is_an_alarm_again(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    life = chat_life(monkeypatch, tmp_path, [say("back")])

    def the_helper_dies(idle: Any) -> str:
        life.locks[-1]._held = False                              # type: ignore[attr-defined]
        threading.Event().wait(0.6)
        return "/exit"

    cfg = load_config(overrides={"guard": {"poll_s": 0.1}})
    console = ScriptedConsole(lambda idle: (idle(5000.0), "hello")[1], the_helper_dies)
    _, run_dir = runner.run_task(cfg, "(chat session)", echo=False, front=ChatFront(console))
    assert life.summary(run_dir)["watchdog_alarm"] == "the GPU lock was lost"


def test_the_reload_takes_a_new_reading_of_what_an_empty_gpu_is(tmp_path: Path,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    life = chat_life(monkeypatch, tmp_path, [say("back")])
    readings = iter([900.0, 1300.0])
    monkeypatch.setattr(runner, "refuse_if_memory_short", lambda cfg: {
        "free_ram_mb": 20000, "free_disk_gb": 90.0, "vram_used_mb": next(readings)})
    console = ScriptedConsole(lambda idle: (idle(5000.0), "hello")[1], "/exit")
    result, _ = runner.run_task(Config(), "(chat session)", echo=False, front=ChatFront(console))
    assert result.reason == "chat_ended"
    assert life.baselines == [900.0, 1300.0]                      # type: ignore[attr-defined]  # hand-back, then tear-down
