"""Chat mode: the same harness, with a person at the keyboard.

    python -m paddock chat [--project DIR] [--label NAME] [--think LEVEL] [--hide-thinking] [--idle-minutes N]

`run` gives the model one task and nobody answers it. `chat` keeps the box,
the model and the conversation alive between your messages:

    you type  ->  the model works (tool calls in the box)  ->  it answers in plain text
       ^                                                                |
       +---------------------  you read it and type again  <------------+

What is the SAME as a run, on purpose. Set-up and tear-down are the runner's
(`run_task`), not a copy of them. So chat has the same walls and the same
ending: the box with no network and no host folders, a COPY of the project,
the memory check before the model is loaded, the watchdog, the GPU lock, the
private model server, and `changes.patch` at the end. Nothing is applied to
your project. A person in the loop does not make the model trusted.

What is DIFFERENT:

  * A turn ends when the model answers WITHOUT a tool call. In a run that is
    a mistake to be corrected (nobody is reading). Here it is the answer.
  * There is no `finish` tool, for the same reason.
  * The limits (turns, time, tokens) count per message, not per session. A
    message that runs into one stops the model's turn, not the session.
  * Esc stops the model's turn and gives you the prompt back.
  * The model stays loaded between messages. After `IDLE_UNLOAD_S` without a
    key press it is unloaded and the GPU lock is given back, so a session
    left open does not hold the GPU and 22 GB of memory for hours. The next
    message takes the lock and loads the model again, after every check that
    a start makes.
  * When old history has to go, whole exchanges go (a request with its
    answer), oldest first: `compact_chat`.
  * The session ends, in order, shortly before its box would end by itself.

Two things here are about speed. The history still only grows at the end
(loop.py explains why that matters), and the notes the harness adds for the
model are appended there too, never inserted earlier.

The first version was reviewed by another model (docs/reviews/review-E-chat-mode.md).
Several of the rules above are answers to what that review found.
"""
from __future__ import annotations

import dataclasses
import json
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .backend import Aborted, BackendError, ToolCall, Turn
from .config import Config
from .console import Console, make_console
from .loop import CUT_OFF, NOTE, PROTECT_SHARE, REPEATING, STUB, AgentLoop, RunResult, message_chars, protected_count
from .sandbox import SandboxError
from .tools import ToolResult

if TYPE_CHECKING:
    from .runner import Session

IDLE_UNLOAD_S = 20 * 60          # no key press for this long: the model is unloaded
BOX_LIFETIME_S = 12 * 3600       # the box ends by itself after this, whatever happens to the harness
KEEP_ALIVE = "24h"               # the harness decides when the model leaves, not the server's timer
WITHOUT_TOOLS = ("finish",)
PROMPT = "you> "
DIFF_LINES = 200                 # how much of the patch /diff prints
MESSAGE_SHARE = 0.5              # one message may fill this much of the model's window, not more
END_MARGIN_S = 600               # the session ends this long (plus one message's time limit) before its box does
COMMANDS = ("/help", "/status", "/diff", "/clear", "/exit", "/quit", "/q")

EMPTY = ("your last message had no text and no tool call. If the work is done, tell the person what you did. "
         "If it is not, continue with a tool call.")
NOT_RUN = "not run: the turn was stopped before this call"
INTERRUPTED_CALL = "stopped: the person interrupted this command"
FORGOT = ("to free context, the {n} oldest exchange{s} with the person {were} removed from your memory. "
          "What was said in {them} is gone, unless you wrote it to /tmp/notes.md. The files in /work are as you left them.")

HELP = """Commands
  /help     this list
  /status   how full the context is, how fast the model is, how much memory the PC has left
  /diff     what the model has changed in the box so far (this stops anything it left running there)
  /clear    start a new conversation; the files in the box stay as they are
  /exit     end the session: the box is destroyed, the changes are saved as a patch, the GPU is freed
Keys
  Enter     send                      a pasted block of several lines is one message
  Ctrl+J    a line break inside a message ("\\" then Enter does the same)
  Esc       while the model works: stop its turn (this also stops what it left running in the box)
            while you type: throw the message away
  Ctrl+C    end the session too; the changes are saved first, so press it once and wait
"""

# Why a turn ended without an answer, said to the person.
ENDINGS = {
    "interrupted": "Stopped. The steps the model had finished are kept (a half-written answer is not); "
                   "your next message goes on from here.",
    "max_steps": "Stopped: the model used every turn allowed for one message. Send a message to let it go on.",
    "max_wall_time": "Stopped: the time limit for one message was reached. Send a message to let it go on.",
    "token_budget": "Stopped: the model wrote as many tokens as one message allows. Send a message to let it go on.",
    "context_full": "Stopped: the conversation no longer fits in the model's memory. /clear starts a new one.",
    "too_many_errors": "Stopped: the model made too many failed tool calls in a row.",
    "stuck_repeating": "Stopped: the model kept sending the same tool call.",
}


def chat_system_prompt(cfg: Config) -> str:
    """Fixed for the whole session. No clock, no session id: it must stay byte-identical."""
    s, b = cfg.sandbox, cfg.budget
    return f"""You are a software agent working with one person at a terminal. You work inside a Linux sandbox. The person reads your answers and replies to them.

How a turn works
- Use tools to look, run and change things. When you write plain text WITHOUT a tool call, your turn ends and the person reads it. So do the work first, then answer.
- Answer briefly and plainly: what you did, what you saw, what is still open. The person cannot see the files in /work, so quote the lines that matter.
- If you need a decision or a fact that only the person has, ask one clear question and stop.

Environment
- You work in /work. It holds a COPY of the project. The original is out of your reach, so nothing you do here can damage it. Be bold: run things, break things, test things.
- There is no network. Python 3.12, pytest, git, gcc, make, ripgrep (rg), jq and curl (for local servers you start yourself) are installed. You cannot install packages.
- Limits: {s.memory} of RAM, {s.cpus:g} CPUs, {s.work_size} of space in /work. A command is killed after {s.tool_timeout_s} seconds unless you pass timeout_s (at most {s.max_tool_timeout_s}).
- Only the first and last part of long output is shown. Send long output to a file, then read the part you need with rg, head, tail or sed -n.
- You have at most {b.max_steps} turns per request. Old tool output is removed from your memory when it fills up, so write facts you will need later to /tmp/notes.md.

How to work
- Look before you change: read the code and run the tests first.
- Use edit_file for small changes and write_file for new files.
- Prove your work by running it. Do not say something works unless you saw it work.
- When you confirm a bug or a security problem, record it with report_finding: one call per problem, with evidence you actually observed."""


def compact_chat(messages: list[dict[str, Any]], asked: list[dict[str, Any]], target_chars: int,
                 protect_chars: int, hard_chars: int | None = None) -> dict[str, int]:
    """`compact` (loop.py) for a history that holds many requests, not one task.

    A run's history is [system, task, steps ...]: the task is message 1 and
    is never touched. A chat's history is

        [system, request, steps, answer, request, steps, answer, ..., request, steps]

    and the generic rule ("keep message 1, delete the oldest steps") goes
    wrong on it: it keeps the FIRST request for ever and deletes later ones,
    so the model reads an old question followed by the answer to another.
    (Review E showed that by running it.) Here the unit that is deleted is a
    whole exchange, a request together with everything up to the next one:

    Stage 1  replace old tool outputs with a one-line stub        (as in `compact`)
    Stage 2  drop the model's old thinking                        (as in `compact`)
    Stage 3  delete the oldest whole exchanges, never the current one, never a recent one
    Stage 4  delete the oldest whole steps of the CURRENT exchange; its request stays
    Stage 5  delete the older exchanges that stage 3 spared because they are recent
    Stage 6  (only if still above `hard_chars`) cut the middle out of recent tool outputs

    The numbers 1 to 5 are the ones in docs/DESIGN.md, section 7.3.

    `asked` are the request messages themselves (the same objects), which is
    how a request is told from a note the harness added.
    """
    stats = {"stubbed": 0, "thinking_dropped": 0, "deleted": 0, "recent_cut": 0, "exchanges_deleted": 0}
    keep = protected_count(messages, protect_chars)
    total = sum(message_chars(m) for m in messages)

    def requests() -> list[int]:
        return [i for i, m in enumerate(messages) if any(m is a for a in asked)]

    for i in range(1, len(messages) - keep):
        if total <= target_chars:
            return stats
        m = messages[i]
        if m.get("role") == "tool" and len(m.get("content") or "") > 300:
            before = message_chars(m)
            m["content"] = STUB.format(n=len(m["content"]))
            total -= before - message_chars(m)
            stats["stubbed"] += 1
    for i in range(1, len(messages) - keep):
        if total <= target_chars:
            return stats
        m = messages[i]
        if m.get("role") == "assistant" and m.get("thinking"):
            total -= len(m["thinking"])
            del m["thinking"]
            stats["thinking_dropped"] += 1
    while total > target_chars:
        starts = requests()
        if len(starts) < 2 or starts[1] > len(messages) - keep:
            break                         # only the current exchange is left, or the next one is protected
        end = starts[1]
        total -= sum(message_chars(m) for m in messages[1:end])
        stats["deleted"] += end - 1
        stats["exchanges_deleted"] += 1
        del messages[1:end]
    starts = requests()
    first = (starts[-1] if starts else 0) + 1         # the first message after the current request
    while total > target_chars and len(messages) - keep > first:
        # Up to (not including) the next reply of the model, so a tool result
        # is never left behind without the call that produced it.
        end = first + 1
        while end < len(messages) - keep and messages[end].get("role") != "assistant":
            end += 1
        total -= sum(message_chars(m) for m in messages[first:end])
        stats["deleted"] += end - first
        del messages[first:end]
    while total > target_chars:
        # Still too big, and what is left of the older exchanges is "recent"
        # (the answer just before this request, for example). Recent is worth
        # keeping only while it fits. Without this, two big messages in a row
        # could never be cut and every later message ended with "context
        # full" (review G, N1). Whole exchanges again, oldest first; the
        # current request is the one thing that always stays.
        starts = requests()
        if len(starts) < 2:
            break
        end = starts[1]
        total -= sum(message_chars(m) for m in messages[1:end])
        stats["deleted"] += end - 1
        stats["exchanges_deleted"] += 1
        del messages[1:end]
    starts = requests()
    first = (starts[-1] if starts else 0) + 1
    if hard_chars is not None:
        for m in messages[first:]:
            if total <= hard_chars:
                break
            body = m.get("content") or ""
            if m.get("role") == "tool" and len(body) > 1600:
                m["content"] = (body[:1000] + f"\n[... {len(body) - 1500} characters removed by the harness "
                                "to fit the context ...]\n" + body[-500:])
                total -= len(body) - len(m["content"])
                stats["recent_cut"] += 1
    return stats


@dataclass
class Reply:
    ended: str                 # "answered", or why the turn stopped without an answer
    text: str = ""
    steps: int = 0
    gen_tokens: int = 0
    gen_ms: float = 0.0
    wall_s: float = 0.0
    fatal: bool = False        # the session cannot go on (watchdog alarm, box gone, model server gone)


class ChatLoop(AgentLoop):
    """The agent loop, one message at a time, with a history that outlives the message.

    It reuses the parent's context accounting and compaction unchanged. What
    it replaces is `run`: there the model works until it calls `finish`, here
    it works until it answers in plain text.
    """

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self.messages: list[dict[str, Any]] = [{"role": "system", "content": chat_system_prompt(self.cfg)}]
        self.requests = 0
        self._carry = ""           # said to the model with the NEXT message: how its last turn ended
        self._asked: list[dict[str, Any]] = []     # the request messages themselves (see compact_chat)

    def forget(self) -> None:
        """A new conversation in the same box."""
        del self.messages[1:]
        self._asked.clear()
        self._counted_len = 0      # the server's token count described the old history
        self._carry = ""
        self.log.event("clear")

    def context_share(self) -> float:
        return self._estimate_tokens(self.messages) / self.num_ctx

    def too_long(self, text: str) -> int:
        """About how many tokens `text` is, if that is more than one message may be. Otherwise 0.

        A message is never cut by compaction (it is the request). One that is
        bigger than the window would make this turn and every later one end
        with "context full", so it is turned away before it enters the history.
        """
        tokens = int(len(text) / self._chars_per_token)
        return tokens if tokens > MESSAGE_SHARE * self.num_ctx else 0

    def _fit_context(self, messages: list[dict[str, Any]], result: RunResult) -> int:
        """The parent's, with `compact_chat` in the place of `compact`."""
        b = self.cfg.budget
        if self._estimate_tokens(messages) > b.compact_high * self.num_ctx:
            before = self._estimate_tokens(messages)
            target = int(b.compact_low * self.num_ctx * self._chars_per_token) - self._tool_chars
            hard = int((self.num_ctx - 1500) * self._chars_per_token) - self._tool_chars
            protect = int(PROTECT_SHARE * self.num_ctx * self._chars_per_token)
            stats = compact_chat(messages, self._asked, max(target, 2000), protect, max(hard, 2000))
            self._asked = [a for a in self._asked if any(m is a for m in messages)]
            self._counted_len = 0               # the server's count describes the old history
            result.compactions += 1
            self.log.event("compaction", tokens_before=before, tokens_after=self._estimate_tokens(messages), **stats)
            n = stats["exchanges_deleted"]
            if n:
                # Said at the END, like every note: the front of the history stays as the server has it.
                messages.append({"role": "user", "content": NOTE + FORGOT.format(
                    n=n, s="" if n == 1 else "s", were="was" if n == 1 else "were", them="it" if n == 1 else "them")})
        return self.num_ctx - self._estimate_tokens(messages) - 128

    def ask(self, text: str, stop: threading.Event,
            on_text: Callable[[str, str], None] | None = None,
            on_tool: Callable[[str, ToolCall, ToolResult | None], None] | None = None) -> Reply:
        """Give the model one message and let it work until it answers.

        `stop` ends the turn: it is set by Esc, and by whoever watches the
        session's own abort flag (the watchdog). Which of the two it was
        decides whether the session can go on.
        """
        cfg, b, messages, total = self.cfg, self.cfg.budget, self.messages, self.result
        self.requests += 1
        said = f"[{NOTE}{self._carry}]\n\n{text}" if self._carry else text
        self._carry = ""
        request = {"role": "user", "content": said}
        messages.append(request)
        self._asked.append(request)
        self.log.event("user", n=self.requests, text=text, sent=said)
        started = self.clock()
        steps = tokens = errors_in_a_row = backend_failures = repeats = empty_answers = 0
        gen_ms = 0.0
        last_call_key = ""
        warn_at = max(int(b.max_steps * 0.8), 1)

        def done(ended: str, answer: str = "", fatal: bool = False) -> Reply:
            wall = round(self.clock() - started, 1)
            total.wall_s = round(total.wall_s + wall, 1)
            if ended == "interrupted":
                self._carry = "the person stopped your previous turn before it finished."
            elif ended != "answered":
                self._carry = f"your previous turn was stopped by the harness before you answered ({ended})."
            self.log.event("reply", n=self.requests, ended=ended, steps=steps, gen_tokens=tokens, wall_s=wall,
                           fatal=fatal)
            return Reply(ended, answer, steps, tokens, gen_ms, wall, fatal)

        def must_stop() -> tuple[str, bool]:
            """(why the turn has to end NOW, whether the session ends with it), or ('', False)."""
            if self.abort.is_set():
                return "aborted: " + self.abort_reason(), True
            # The clock before `stop`: when the time for one message is up, the
            # session's key watcher sets `stop` as well, to cut a reply that is
            # still being written. That is the time limit, not the person.
            if self.clock() - started > b.max_wall_s:
                return "max_wall_time", False
            if stop.is_set():
                return "interrupted", False
            return "", False

        while True:
            # Every exit below is decided by the harness or the person, never by the model.
            why, fatal = must_stop()
            if why:
                return done(why, fatal=fatal)
            if steps >= b.max_steps:
                return done("max_steps")
            if tokens >= b.max_generated_tokens:
                return done("token_budget")

            room = self._fit_context(messages, total)
            if room < 400:
                return done("context_full")
            sent_chars = sum(message_chars(m) for m in messages)
            try:
                turn: Turn = self.backend.chat(
                    messages, self.toolbox.specs, abort=stop,
                    options={"num_predict": min(cfg.model.max_tokens_per_turn, room)},
                    on_text=on_text)                                  # type: ignore[call-arg]
                backend_failures = 0
            except Aborted:
                why, fatal = must_stop()
                return done(why or "interrupted", fatal=fatal)
            except BackendError as exc:
                backend_failures += 1
                self.log.event("backend_error", error=str(exc)[:500], attempt=backend_failures)
                if backend_failures >= 2:
                    return done("backend_error", str(exc)[:500], fatal=True)
                time.sleep(2.0)
                continue

            steps += 1
            total.steps += 1
            m = turn.metrics
            wrote = m.gen_tokens or int((len(turn.content) + len(turn.thinking)) / self._chars_per_token)
            tokens += wrote
            total.gen_tokens += wrote
            gen_ms += m.gen_ms
            metrics = {**vars(m), "gen_tps": round(m.gen_tps, 2), "prompt_tps": round(m.prompt_tps, 1)}
            total.turns.append(metrics)
            self.log.event("turn", step=total.steps, metrics=metrics, thinking=turn.thinking,
                           content=turn.content, calls=[c.name for c in turn.tool_calls])
            messages.append(turn.as_message())
            self._record_count(sent_chars, len(messages), m.prompt_tokens, m.gen_tokens)

            if not turn.tool_calls:
                if m.done_reason == "length":
                    errors_in_a_row += 1
                    if errors_in_a_row >= b.max_consecutive_errors:
                        return done("too_many_errors")
                    messages.append({"role": "user", "content": NOTE + CUT_OFF})
                    continue
                if not turn.content.strip() and empty_answers < 1:
                    empty_answers += 1         # only thinking came back: ask once, then take it as it is
                    messages.append({"role": "user", "content": NOTE + EMPTY})
                    continue
                return done("answered", turn.content)

            for at, call in enumerate(turn.tool_calls):
                # Asked again before EVERY call: one turn can hold many calls,
                # and each may run for minutes.
                why, fatal = must_stop()
                if why:
                    # Every call the model made gets an answer, also the ones
                    # that never ran. A history with a call and no result is
                    # one the model was never trained to read.
                    for skipped in turn.tool_calls[at:]:
                        messages.append({"role": "tool", "tool_name": skipped.name, "content": NOT_RUN})
                    return done(why, fatal=fatal)
                if on_tool:
                    on_tool("call", call, None)
                try:
                    res = self.toolbox.execute(call, abort=stop,
                                               time_left_s=b.max_wall_s - (self.clock() - started))
                except SandboxError as exc:
                    self.log.event("sandbox_error", error=str(exc)[:500])
                    for skipped in turn.tool_calls[at:]:
                        messages.append({"role": "tool", "tool_name": skipped.name, "content": NOT_RUN})
                    return done("sandbox_lost", str(exc)[:500], fatal=True)
                if (stop.is_set() and not self.abort.is_set() and not res.ok
                        and "the run is being ended" in res.content
                        and self.clock() - started <= b.max_wall_s):
                    # The box says "the run is being ended". It is not: say what
                    # happened. Only that answer is replaced: a call that failed
                    # for a reason of its own keeps its own error.
                    res.content = INTERRUPTED_CALL
                total.tool_calls += 1
                self.log.event("tool", step=total.steps, name=call.name, arguments=call.arguments,
                               ok=res.ok, result=res.content, meta=res.meta)
                messages.append({"role": "tool", "tool_name": call.name, "content": res.content})
                if on_tool:
                    on_tool("result", call, res)
                # A failed COMMAND (exit code 1) is normal work. A failed CALL
                # (unknown tool, bad arguments, sandbox trouble) is the model flailing.
                flailing = not res.ok and "exit_code" not in res.meta
                if flailing:
                    total.tool_errors += 1
                    errors_in_a_row += 1
                else:
                    errors_in_a_row = 0
                key = call.name + json.dumps(call.arguments, sort_keys=True, default=str)
                repeats = repeats + 1 if key == last_call_key else 1
                last_call_key = key

            if errors_in_a_row >= b.max_consecutive_errors:
                return done("too_many_errors")
            if repeats >= b.max_identical_calls:
                return done("stuck_repeating")
            notes = [REPEATING] if repeats == b.max_identical_calls - 1 else []
            if steps == warn_at:
                notes.append(f"{max(b.max_steps - steps, 0)} turns left for this request. "
                             "Finish the most important thing, then answer the person.")
            if notes:
                messages.append({"role": "user", "content": NOTE + " Also: ".join(notes)})


# ---- what the person sees ------------------------------------------------------------

def command_of(text: str) -> str:
    """Which command a line is. "" for a message to the model, "?" for a line that looks like a mistyped command."""
    words = text.split()
    if len(words) != 1 or not words[0].startswith("/"):
        # More than one word is a sentence, whatever it starts with: "/work is
        # empty, why?" and "/tmp/x.py fails" are for the model, which is told
        # that its folder is /work. So is "/help me with this".
        return ""
    word = words[0].lower()
    if word in COMMANDS:
        return word
    return "" if ("/" in word[1:] or "." in word) else "?"      # a lone path is a message; "/stauts" is a slip


def describe(call: ToolCall) -> str:
    """One line for a tool call. The arguments are the model's, so nothing here assumes their shape."""
    a = call.arguments if isinstance(call.arguments, dict) else {}

    def one_line(value: Any, limit: int) -> str:
        text = str(value if value is not None else "")
        first = text.strip().split("\n", 1)[0]
        return first[:limit] + (" ..." if len(first) > limit or "\n" in text.strip() else "")

    if call.name == "bash":
        return "$ " + one_line(a.get("command"), 160)
    if call.name == "read_file":
        return "read " + one_line(a.get("path"), 120)
    if call.name == "write_file":
        return f"write {one_line(a.get('path'), 120)} ({len(str(a.get('content') or ''))} characters)"
    if call.name == "edit_file":
        return "edit " + one_line(a.get("path"), 120)
    if call.name == "report_finding":
        return f"finding [{one_line(a.get('severity'), 12)}] {one_line(a.get('title'), 120)}"
    return one_line(call.name, 40) + " " + one_line(json.dumps(a, ensure_ascii=True, default=str), 120)


class Printer:
    """Shows one turn as it happens: thinking (dim), tool calls, tool results (first line), the answer."""

    def __init__(self, console: Console, show_thinking: bool = True):
        self.con, self.show_thinking = console, show_thinking
        self._section = ""
        self._line_start = True
        self._said_thinking = False
        self._answer_shown = False     # has text arrived since the last tool call?

    def _put(self, text: str, style: str = "", indent: str = "") -> None:
        if not text:
            return
        if indent:
            parts = text.split("\n")
            for i, part in enumerate(parts):
                if part and (self._line_start if i == 0 else True):
                    parts[i] = indent + part
            shown = "\n".join(parts)
        else:
            shown = text
        self.con.write(shown, style)
        self._line_start = text.endswith("\n")

    def _section_is(self, name: str) -> None:
        if name != self._section:
            if not self._line_start:
                self._put("\n")
            self._section = name

    def text(self, kind: str, piece: str) -> None:
        """Called by the backend for every piece of text as it arrives."""
        if kind == "thinking":
            if self.show_thinking:
                self._section_is("thinking")
                self._put(piece, "dim", "  ")
            elif not self._said_thinking:
                self._section_is("thinking")
                self._put("  thinking ...\n", "dim")
                self._said_thinking = True
            return
        if self._section != "content":
            self._section_is("content")
            self._put("\n")
        self._put(piece)
        self._answer_shown = True

    def tool(self, phase: str, call: ToolCall, res: ToolResult | None) -> None:
        if phase == "call":
            self._section_is("tool")
            self._put("  " + describe(call) + "\n", "tool")
            self._said_thinking = self._answer_shown = False
            return
        if res is None:
            return
        lines = res.content.strip().split("\n")
        more = f"  (+{len(lines) - 1} more lines)" if len(lines) > 1 else ""
        self._put("    " + lines[0][:160] + more + "\n", "dim" if res.ok else "bad")

    def finish(self, reply: Reply, context_share: float) -> None:
        if reply.ended == "answered" and reply.text.strip() and not self._answer_shown:
            # The answer normally arrives piece by piece through `text`. A model
            # server that does not stream hands it over whole, here.
            self._section_is("content")
            self._put("\n" + reply.text)
        if not self._line_start:
            self._put("\n")
        if reply.ended in ENDINGS:
            self._put("\n" + ENDINGS[reply.ended] + "\n", "note")
        elif reply.ended != "answered":
            self._put(f"\nThe session cannot go on: {reply.ended}" + (f"\n{reply.text}" if reply.text else "") + "\n",
                      "bad")
        elif not reply.text.strip():
            self._put("\n(the model gave no answer)\n", "dim")
        speed = f"{reply.gen_tokens / (reply.gen_ms / 1000):.0f} tok/s, " if reply.gen_ms > 0 else ""
        self._put(f"\n  {reply.steps} turn{'' if reply.steps == 1 else 's'}, {reply.gen_tokens} tokens, {speed}"
                  f"{reply.wall_s:.0f} s, context {100 * context_share:.0f}% full\n", "dim")


class _Either:
    """Two flags read as one, for `read_message`, which watches a single flag while it waits."""

    def __init__(self, *flags: threading.Event):
        self._flags = flags

    def is_set(self) -> bool:
        return any(flag.is_set() for flag in self._flags)


class ChatFront:
    """The part of chat mode that `run_task` calls once its set-up is done."""

    without_tools = WITHOUT_TOOLS
    box_lifetime_s = BOX_LIFETIME_S

    def __init__(self, console: Console | None = None, show_thinking: bool = True,
                 idle_unload_s: float = IDLE_UNLOAD_S):
        self.console = console or make_console()
        self.show_thinking = show_thinking
        self.idle_unload_s = idle_unload_s
        self.began = False            # True once the set-up is done and the person can type

    def make_loop(self, s: "Session") -> ChatLoop:
        return ChatLoop(s.backend, s.toolbox, s.cfg, s.log, s.abort, s.abort_reason)

    def converse(self, loop: ChatLoop, s: "Session") -> RunResult:
        from .runner import LoadStopped, PreflightError      # here, not at the top: runner is the caller

        self.began = True
        con, result = self.console, loop.result
        loaded = True
        handed_back = False                    # the idle hand-back happened AND was confirmed (for /status)
        reason = "chat_ended"
        # The box ends by itself after `box_lifetime_s`, and its files with it.
        # So the session ends a little earlier, in order, while one more
        # message and the saving of the changes still fit.
        margin_s = s.cfg.budget.max_wall_s + END_MARGIN_S
        until = time.strftime("%H:%M", time.localtime(time.time() + s.box_ends_at - time.monotonic() - margin_s))
        over = threading.Event()
        con.write(f"\nReady. The model works in a sandbox on a copy of the project; nothing is applied to your "
                  f"files.\n/help lists the commands. Esc stops the model, /exit ends the session.\n"
                  f"The session can stay open until {until}. Everything is recorded in {s.run_dir}\n\n", "note")

        def time_is_up() -> bool:
            return s.box_ends_at - time.monotonic() < margin_s

        def idle(seconds: float) -> bool:
            nonlocal loaded, handed_back
            if time_is_up():
                over.set()                     # ends the wait for a message; see below
                return False
            if not loaded or self.idle_unload_s <= 0 or seconds < self.idle_unload_s:
                return False
            pause = f"{int(seconds // 60)} minutes" if seconds >= 120 else f"{int(seconds)} seconds"
            con.write(f"\nNo key press for {pause}: unloading the model ...\n", "note")
            try:
                problem = s.unload()
            except Exception as exc:  # noqa: BLE001 - a hand-back that failed must not end the session
                problem = f"{type(exc).__name__}: {exc}"[:200]
            loaded = False                     # the next message asks the runner, which looks before it loads
            handed_back = not problem
            s.log.event("idle_unload", after_s=round(seconds), problem=problem)
            if problem:
                con.write(f"The GPU was NOT handed back: {problem}. The session goes on.\n", "bad")
            else:
                con.write("The model is unloaded and the GPU is handed back, lock included. "
                          "Your next message loads it again (about 20 seconds).\n", "note")
            return True

        while True:
            text = con.read_message(PROMPT, _Either(s.abort, over), idle)
            if text is None or time_is_up():
                if s.abort.is_set():
                    reason = "aborted: " + s.abort_reason()
                    con.write(f"\nThe session was stopped: {s.abort_reason()}\n", "bad")
                elif time_is_up():
                    reason = "session_time_limit"
                    con.write("\nThis session has been open for as long as its sandbox lives. It ends now, in "
                              "order, so that the changes are saved"
                              + (" (your last message was not sent)" if text and not command_of(text) else "")
                              + ".\n", "bad")
                break
            command = command_of(text)
            if command:
                state = "loaded" if loaded else ("unloaded (idle), GPU handed back" if handed_back else
                                                 "asked to unload, but the GPU was not handed back")
                if self._command(command, text, loop, s, state) == "leave":
                    break
                continue
            first = text.split()[0].lower().rstrip(",.!?;:") if text.split() else ""
            if first in COMMANDS:
                # "/exit now" is a sentence, so it goes to the model. Said out
                # loud, because the person may have meant the command (review H).
                con.write(f"(sent to the model as a message. {first} on a line of its own is the command.)\n", "note")
            too_long = loop.too_long(text)
            if too_long:
                con.write(f"That message was not sent: it is about {too_long} tokens, and one message may be "
                          f"{int(MESSAGE_SHARE * loop.num_ctx)} (half of what the model can hold at once). "
                          "Put the text into a file of the project, or send it in parts.\n", "bad")
                continue
            # Asked before EVERY message, not only after an idle unload: a model
            # server that is not ours drops the model by its own timer, and the
            # next request would then load 22 GB with none of the checks of a
            # start (review G, N2).
            if not loaded or not s.model_loaded():
                con.write("loading the model ...\n", "note")
                try:
                    s.reload()
                except (PreflightError, OSError) as exc:
                    con.write(f"The model was not loaded: {exc}\nYour message was not sent. "
                              "Send it again when that has changed.\n", "bad")
                    loaded = False
                    continue
                except LoadStopped:
                    reason = "aborted: " + s.abort_reason()
                    break
                except BackendError as exc:
                    reason = f"backend_error: {exc}"[:400]
                    con.write(f"The model could not be loaded again: {exc}\n", "bad")
                    break
                loaded, handed_back = True, False
            reply = self._one_message(loop, s, text)
            if reply.fatal:
                reason = reply.ended
                break
        result.reason = reason
        result.summary = f"chat session, {loop.requests} message{'' if loop.requests == 1 else 's'}"
        s.log.event("run_end", reason=reason, summary=result.summary, steps=result.steps,
                    gen_tokens=result.gen_tokens, wall_s=result.wall_s, tool_calls=result.tool_calls,
                    tool_errors=result.tool_errors, compactions=result.compactions)
        con.write("\nending the session (saving the changes, destroying the box, freeing the GPU) ...\n", "note")
        return result

    def _one_message(self, loop: ChatLoop, s: "Session", text: str) -> Reply:
        con = self.console
        stop, finished, ctrl_c = threading.Event(), threading.Event(), threading.Event()
        began, limit_s = time.monotonic(), s.cfg.budget.max_wall_s

        def watch() -> None:
            """Esc, an alarm of the watchdog, or the time limit of one message ends the turn.

            Looked at twenty times a second. The loop itself looks at the alarm
            and the clock too, but only between two steps. This thread is what
            cuts a reply that is being written, or a command that is running.
            """
            keys_work = True
            while not finished.wait(0.05):
                if s.abort.is_set() or time.monotonic() - began > limit_s + 1:
                    stop.set()
                    return
                if not keys_work:
                    continue
                try:
                    if con.escape_pressed():
                        stop.set()
                        return
                except KeyboardInterrupt:
                    ctrl_c.set()
                    stop.set()
                    return
                except Exception:  # noqa: BLE001 - a keyboard that cannot be read
                    # Esc does not work any more. The alarm still has to: it is
                    # this thread that passes it on to a command that is running.
                    keys_work = False

        watcher = threading.Thread(target=watch, daemon=True, name="paddock-chat-keys")
        watcher.start()
        printer = Printer(con, self.show_thinking)
        try:
            reply = loop.ask(text, stop, on_text=printer.text, on_tool=printer.tool)
        finally:
            finished.set()
            watcher.join(timeout=2)
        if ctrl_c.is_set():
            raise KeyboardInterrupt
        printer.finish(reply, loop.context_share())
        return reply

    def _command(self, name: str, text: str, loop: ChatLoop, s: "Session", model_state: str) -> str:
        con = self.console
        if name in ("/exit", "/quit", "/q"):
            return "leave"
        if name == "/help":
            con.write(HELP)
        elif name == "/clear":
            loop.forget()
            con.write("New conversation. The files in the box are as they were.\n", "note")
        elif name == "/status":
            r = loop.result
            worst = s.worst()
            last = r.turns[-1] if r.turns else {}
            con.write(
                f"  messages {loop.requests}, model turns {r.steps}, tool calls {r.tool_calls}, "
                f"tokens written {r.gen_tokens}\n"
                f"  context {100 * loop.context_share():.0f}% of {loop.num_ctx} tokens, "
                f"cut down {r.compactions} time{'' if r.compactions == 1 else 's'}\n"
                f"  last turn: wrote at {last.get('gen_tps', 0)} tok/s, read at {last.get('prompt_tps', 0)} tok/s\n"
                f"  model {model_state}; lowest free RAM this session "
                f"{worst.get('min_free_ram_mb', '?')} MB, lowest room before Windows' memory limit "
                f"{worst.get('min_free_commit_mb', '?')} MB\n"
                f"  record: {s.run_dir}\n")
        elif name == "/diff":
            self._diff(s)
        else:
            con.write(f"There is no command {text.split()[0]}. /help lists them.\n", "bad")
        return ""

    def _diff(self, s: "Session") -> None:
        con = self.console
        try:
            changes = s.sandbox.export_changes(s.baseline, s.run_dir)
        except SandboxError as exc:
            con.write(f"The changes could not be read: {exc}\n", "bad")
            return
        counts = changes.get("counts") or {}
        patch: Path = s.run_dir / "changes.patch"
        con.write(f"  added {counts.get('added', 0)}, changed {counts.get('modified', 0)}, "
                  f"deleted {counts.get('deleted', 0)}"
                  + ("" if changes.get("complete", True) else "  (INCOMPLETE: see the notes in summary.json)")
                  + f"\n  full patch: {patch}\n", "note")
        try:
            lines = patch.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return
        con.write("\n".join(lines[:DIFF_LINES]) + ("\n" if lines else ""), "dim")
        if len(lines) > DIFF_LINES:
            con.write(f"  ... {len(lines) - DIFF_LINES} more lines in the file\n", "note")


def chat_main(cfg: Config, project: Path | None, label: str = "chat", show_thinking: bool = True,
              think: bool | str | None = None, console: Console | None = None,
              idle_unload_s: float = IDLE_UNLOAD_S) -> int:
    """Exit code: 0 the session ended as asked and cleanly, 1 it ended some other way, 2 it never started.

    "Never started" includes a Ctrl+C or an alarm while the model was still
    loading: no prompt was ever shown.
    `idle_unload_s` of 0 or less: the model is never unloaded while the session is open.
    """
    from .runner import PreflightError, run_task
    from .textsafe import visible

    if cfg.budget.max_wall_s + END_MARGIN_S >= BOX_LIFETIME_S - 600:
        # The session ends itself one message's time limit before its box
        # does. With a limit this long that moment would be at the start.
        print(f"not started: budget.max_wall_s is {cfg.budget.max_wall_s} s, and a chat session's sandbox lives "
              f"{BOX_LIFETIME_S} s. Use a time limit under {BOX_LIFETIME_S - END_MARGIN_S - 600} s per message.")
        return 2
    model = cfg.model
    if model.own_server:
        # Only with a server of our own, which Windows ends together with the
        # harness. With `own_server = false` the timer in the config is the
        # last thing that takes the model off the GPU after a hard kill, so
        # it is left as it is (and the session asks before every message
        # whether the model is still there).
        #
        # The server's prompt cache is switched off. It keeps old conversations
        # in system RAM (up to 8 GB) for the case that a later request returns
        # to one. A chat never does, and every /clear and every cut of the
        # history would put about 3 GB there (lab notebook, E12). A value from
        # the config file wins.
        model = dataclasses.replace(model, keep_alive=KEEP_ALIVE,
                                    server_env={"LLAMA_ARG_CACHE_RAM": "0", **model.server_env})
    if think is not None:
        model = dataclasses.replace(model, think=think)
    cfg = dataclasses.replace(cfg, model=model)
    front = ChatFront(console, show_thinking, idle_unload_s)
    try:
        result, run_dir = run_task(cfg, "(chat session)", project, label, front=front)
    except PreflightError as exc:
        print("not started:", exc)
        return 2
    print(f"\nended: {visible(result.reason)}   turns={result.steps}  tokens={result.gen_tokens}  "
          f"model time={result.wall_s}s")
    print("folder:", run_dir)
    try:
        summary = json.loads((run_dir / "summary.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        summary = {"teardown_problems": ["summary.json could not be read"]}
    counts = (summary.get("changes") or {}).get("counts") or {}
    if any(counts.get(k) for k in ("added", "modified", "deleted")):
        print(f"changes: added {counts.get('added', 0)}, changed {counts.get('modified', 0)}, "
              f"deleted {counts.get('deleted', 0)} -> {run_dir / 'changes.patch'} (read it before you use it)")
    problems = summary.get("teardown_problems")
    if problems:
        print("CLEAN-UP PROBLEMS (check `python -m paddock doctor`):")
        for line in problems:
            print("  -", visible(str(line)))
    if result.reason.startswith("setup_failed") or not front.began:
        return 2
    # Ctrl+C is one of the ways to leave a chat, so it counts as "ended as asked".
    return 0 if result.reason in ("chat_ended", "session_time_limit", "aborted: Ctrl+C") and not problems else 1
