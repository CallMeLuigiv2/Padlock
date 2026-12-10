"""The agent loop: the part of a harness that turns a text model into a worker.

One pass of the loop:

    ask the model  ->  it answers with tool calls  ->  run each call in the box
         ^                                                      |
         +----------------  add the results to the history  <---+

The model decides WHAT to do. The loop decides whether it may keep going. Every
way a run can end is listed in `run`, and none of them depends on the model
agreeing to stop.

Two things here are about speed, not safety:

  * The history only ever grows at the end. The model server keeps its work for
    the part of the prompt it has already read (the KV cache), so if the first
    9,000 tokens are byte-for-byte the same as last turn, only the new tail is
    read. Anything that changes early text (a clock in the system prompt, tools
    in a different order) throws that away and every turn re-reads everything.

  * When the context window fills up, old tool output is cut in ONE big step
    down to a low-water mark, not a little every turn. Each cut rewrites early
    history and costs one full re-read, so cuts must be rare.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .backend import Aborted, Backend, BackendError, Turn
from .config import Config
from .sandbox import SandboxError
from .tools import Toolbox
from .transcript import Transcript

NOTE = "Note from the harness: "
NUDGE = ("your last message had no tool call. Nobody is reading your messages. "
         "If the task is done, call finish with a summary. If it is not, continue with a tool call.")
CUT_OFF = ("your last message hit the length limit and was cut off. "
           "Continue from where you were, in smaller steps.")
REPEATING = ("you sent the same tool call several times in a row with the same result. "
             "Try something different.")
STUB = "[old tool output removed by the harness to free context ({n} characters). Run it again if you need it.]"
PROTECT_SHARE = 0.25     # compaction never touches the newest quarter of the window


def system_prompt(cfg: Config) -> str:
    """Fixed for the whole run. No clock, no run id: it must stay byte-identical."""
    s, b = cfg.sandbox, cfg.budget
    return f"""You are an autonomous software agent working alone inside a Linux sandbox. No human is watching and nobody will answer questions. Make reasonable decisions yourself and keep working until the task is done.

Environment
- You work in /work. It holds a COPY of the project. The original is out of your reach, so nothing you do here can damage it. Be bold: run things, break things, test things.
- There is no network. Python 3.12, pytest, git, gcc, make, ripgrep (rg), jq and curl (for local servers you start yourself) are installed. You cannot install packages.
- Limits: {s.memory} of RAM, {s.cpus:g} CPUs, {s.work_size} of space in /work. A command is killed after {s.tool_timeout_s} seconds unless you pass timeout_s (at most {s.max_tool_timeout_s}).
- Only the first and last part of long output is shown. Send long output to a file, then read the part you need with rg, head, tail or sed -n.
- You have at most {b.max_steps} turns. Old tool output is removed from your memory when it fills up, so write facts you will need later to /tmp/notes.md.

How to work
- Look before you change: read the code and run the tests first.
- Use edit_file for small changes and write_file for new files.
- Prove your work by running it. Do not claim something works unless you saw it work.
- When you confirm a bug or a security problem, record it with report_finding: one call per problem, with evidence you actually observed.
- When the task is done, or you are sure you cannot do more, call finish with a summary of what you did, what you verified and what is still open."""


def message_chars(msg: dict[str, Any]) -> int:
    n = len(msg.get("content") or "") + len(msg.get("thinking") or "")
    if msg.get("tool_calls"):
        n += len(json.dumps(msg["tool_calls"]))
    return n + 20   # role markers and separators


def protected_count(messages: list[dict[str, Any]], protect_chars: int) -> int:
    """How many of the NEWEST messages compaction must leave alone.

    Always the last step (the model's latest reply and its tool results), then
    whole earlier steps for as long as they fit in `protect_chars`. A budget in
    characters, not a fixed number of messages: three huge file reads must not be
    able to claim the whole window as "recent".
    """
    n = len(messages)
    i = n - 1
    while i > 2 and messages[i].get("role") != "assistant":
        i -= 1
    used = sum(message_chars(m) for m in messages[i:])
    while i > 2:
        j = i - 1
        while j > 2 and messages[j].get("role") != "assistant":
            j -= 1
        cost = sum(message_chars(m) for m in messages[j:i])
        if used + cost > protect_chars:
            break
        used, i = used + cost, j
    return n - max(i, 2)


def compact(messages: list[dict[str, Any]], target_chars: int, protect_chars: int,
            hard_chars: int | None = None) -> dict[str, int]:
    """Shrink the history IN PLACE. Oldest first, cheapest loss first.

    Stage 1  replace old tool outputs with a one-line stub
    Stage 2  drop the model's old thinking
    Stage 3  delete the oldest whole steps
    Stage 4  (only if still above `hard_chars`) cut the middle out of recent tool outputs

    Stages 1-3 aim for `target_chars` and never touch the system prompt, the
    task (messages 0 and 1) or the protected newest messages. Stage 4 exists so
    that the prompt can never be bigger than the window: it runs only when the
    history would otherwise not fit at all.

    A stub, once written, never changes again. So the next compaction leaves the
    already-stubbed front of the history byte-identical, and the server's cache
    for that part survives.
    """
    stats = {"stubbed": 0, "thinking_dropped": 0, "deleted": 0, "recent_cut": 0}
    keep = protected_count(messages, protect_chars)
    total = sum(message_chars(m) for m in messages)
    for i in range(2, len(messages) - keep):
        if total <= target_chars:
            return stats
        m = messages[i]
        if m.get("role") == "tool" and len(m.get("content") or "") > 300:
            before = message_chars(m)
            m["content"] = STUB.format(n=len(m["content"]))
            total -= before - message_chars(m)
            stats["stubbed"] += 1
    for i in range(2, len(messages) - keep):
        if total <= target_chars:
            return stats
        m = messages[i]
        if m.get("role") == "assistant" and m.get("thinking"):
            total -= len(m["thinking"])
            del m["thinking"]
            stats["thinking_dropped"] += 1
    while total > target_chars and len(messages) - keep > 2:
        # Delete from index 2 up to (not including) the next assistant message, so a
        # tool result is never left behind without the call that produced it.
        end = 3
        while end < len(messages) - keep and messages[end].get("role") != "assistant":
            end += 1
        total -= sum(message_chars(m) for m in messages[2:end])
        stats["deleted"] += end - 2
        del messages[2:end]
    if hard_chars is not None:
        for m in messages[2:]:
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
class RunResult:
    reason: str
    summary: str = ""
    steps: int = 0
    gen_tokens: int = 0
    wall_s: float = 0.0
    tool_calls: int = 0
    tool_errors: int = 0
    compactions: int = 0
    turns: list[dict[str, Any]] = field(default_factory=list)


class AgentLoop:
    def __init__(self, backend: Backend, toolbox: Toolbox, cfg: Config, transcript: Transcript,
                 abort: threading.Event | None = None, abort_reason: Callable[[], str] | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.backend, self.toolbox, self.cfg, self.log = backend, toolbox, cfg, transcript
        self.abort = abort or threading.Event()
        self.abort_reason = abort_reason or (lambda: "aborted")
        self.clock = clock
        # Filled in as the run goes. If the harness itself fails half-way, the
        # runner can still report the turns that did happen.
        self.result = RunResult(reason="")
        self.num_ctx = int(cfg.model.options.get("num_ctx", 8192))
        self._tool_chars = len(json.dumps(toolbox.specs))
        self._chars_per_token = 3.5      # first guess; corrected from the server's real counts
        self._counted_tokens = 0         # tokens the server counted for messages[:_counted_len]
        self._counted_len = 0            # 0 = no valid count (start of run, or just compacted)

    # ---- context accounting ---------------------------------------------------
    # The harness cannot count tokens itself (only the server has the tokenizer),
    # so it uses the server's own count wherever one exists and guesses only the
    # part the server has not seen yet:
    #
    #   tokens now = [counted by the server last turn] + [new tail, chars / ratio]
    #
    # After a compaction the counted part no longer matches the history, so the
    # whole thing is guessed once, until the next turn brings a fresh count.
    def _estimate_tokens(self, messages: list[dict[str, Any]]) -> int:
        if self._counted_len and self._counted_len <= len(messages):
            tail = sum(message_chars(m) for m in messages[self._counted_len:])
            return self._counted_tokens + int(tail / self._chars_per_token)
        chars = sum(message_chars(m) for m in messages) + self._tool_chars
        return int(chars / self._chars_per_token)

    def _record_count(self, sent_chars: int, n_messages: int, prompt_tokens: int, gen_tokens: int) -> None:
        """Called after each turn with what the server measured."""
        if prompt_tokens <= 0:
            return
        self._counted_tokens = prompt_tokens + gen_tokens
        self._counted_len = n_messages          # history up to and including the new reply
        if prompt_tokens >= 800:
            # Learn this model's characters-per-token slowly, so one odd turn cannot swing it.
            observed = min(max((sent_chars + self._tool_chars) / prompt_tokens, 2.0), 6.0)
            self._chars_per_token = 0.7 * self._chars_per_token + 0.3 * observed

    def _fit_context(self, messages: list[dict[str, Any]], result: RunResult) -> int:
        """Compact if needed. Returns how many tokens the model may generate this turn."""
        b = self.cfg.budget
        if self._estimate_tokens(messages) > b.compact_high * self.num_ctx:
            before = self._estimate_tokens(messages)
            target = int(b.compact_low * self.num_ctx * self._chars_per_token) - self._tool_chars
            # "Hard" = the most the prompt may be while still leaving room to write an answer.
            hard = int((self.num_ctx - 1500) * self._chars_per_token) - self._tool_chars
            protect = int(PROTECT_SHARE * self.num_ctx * self._chars_per_token)
            stats = compact(messages, max(target, 2000), protect, max(hard, 2000))
            self._counted_len = 0               # the server's count describes the old history
            result.compactions += 1
            self.log.event("compaction", tokens_before=before, tokens_after=self._estimate_tokens(messages), **stats)
        return self.num_ctx - self._estimate_tokens(messages) - 128

    # ---- the loop ----------------------------------------------------------------
    def run(self, task: str) -> RunResult:
        cfg, b = self.cfg, self.cfg.budget
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": system_prompt(cfg)},
            {"role": "user", "content": task},
        ]
        result = self.result = RunResult(reason="")
        started = self.clock()
        errors_in_a_row = backend_failures = nudges = repeats = 0
        last_call_key = ""
        warn_at = max(int(b.max_steps * 0.8), 1)
        warned = False

        def end(reason: str, summary: str = "") -> RunResult:
            result.reason, result.summary = reason, summary
            result.wall_s = round(self.clock() - started, 1)
            self.log.event("run_end", reason=reason, summary=summary, steps=result.steps,
                           gen_tokens=result.gen_tokens, wall_s=result.wall_s,
                           tool_calls=result.tool_calls, tool_errors=result.tool_errors,
                           compactions=result.compactions)
            return result

        def must_stop() -> str:
            """Why the run has to end NOW, or ''. Asked before every model turn and before every tool call."""
            if self.clock() - started > b.max_wall_s:
                return "max_wall_time"
            if self.abort.is_set():
                return "aborted: " + self.abort_reason()
            return ""

        def tell(notes: list[str]) -> None:
            """At most ONE harness message per step, always at the very end of the history."""
            nonlocal warned
            if result.steps >= warn_at and not warned:
                warned = True
                notes.append(f"{max(b.max_steps - result.steps, 0)} turns left. "
                             "Finish the most important thing, then call finish.")
            if notes:
                messages.append({"role": "user", "content": NOTE + " Also: ".join(notes)})

        while True:
            # Every exit below is decided by the harness, never by the model.
            why = must_stop()
            if why:
                return end(why)
            if result.steps >= b.max_steps:
                return end("max_steps")
            if result.gen_tokens >= b.max_generated_tokens:
                return end("token_budget")

            room = self._fit_context(messages, result)
            if room < 400:
                return end("context_full")
            sent_chars = sum(message_chars(m) for m in messages)
            try:
                turn: Turn = self.backend.chat(
                    messages, self.toolbox.specs, abort=self.abort,
                    options={"num_predict": min(cfg.model.max_tokens_per_turn, room)})
                backend_failures = 0
            except Aborted:
                return end(must_stop() or "aborted: " + self.abort_reason())
            except BackendError as exc:
                backend_failures += 1
                self.log.event("backend_error", error=str(exc)[:500], attempt=backend_failures)
                if backend_failures >= 2:
                    return end("backend_error", str(exc)[:500])
                time.sleep(2.0)
                continue

            result.steps += 1
            m = turn.metrics
            # If the server ever leaves the count out, guess it from the text. A
            # budget that silently stops counting is not a budget.
            result.gen_tokens += m.gen_tokens or int((len(turn.content) + len(turn.thinking))
                                                     / self._chars_per_token)
            metrics = {**vars(m), "gen_tps": round(m.gen_tps, 2), "prompt_tps": round(m.prompt_tps, 1)}
            result.turns.append(metrics)
            self.log.event("turn", step=result.steps, metrics=metrics, thinking=turn.thinking,
                           content=turn.content, calls=[c.name for c in turn.tool_calls])
            messages.append(turn.as_message())
            self._record_count(sent_chars, len(messages), m.prompt_tokens, m.gen_tokens)

            if not turn.tool_calls:
                if m.done_reason == "length":
                    errors_in_a_row += 1
                    if errors_in_a_row >= b.max_consecutive_errors:
                        return end("too_many_errors")
                    tell([CUT_OFF])
                elif nudges < b.max_nudges:
                    nudges += 1           # counts text-only turns IN A ROW (reset below)
                    tell([NUDGE])
                else:
                    return end("stopped_without_finish", turn.content)
                continue
            nudges = 0

            for call in turn.tool_calls:
                # The stop rules are asked again before EVERY call. One turn can
                # hold many calls, and each may run for minutes; a kill switch
                # that only works between turns could be an hour late.
                why = must_stop()
                if why:
                    return end(why)
                try:
                    res = self.toolbox.execute(call, abort=self.abort,
                                               time_left_s=b.max_wall_s - (self.clock() - started))
                except SandboxError as exc:
                    self.log.event("sandbox_error", error=str(exc)[:500])
                    return end(must_stop() or "sandbox_lost", str(exc)[:500])
                result.tool_calls += 1
                self.log.event("tool", step=result.steps, name=call.name, arguments=call.arguments,
                               ok=res.ok, result=res.content, meta=res.meta)
                messages.append({"role": "tool", "tool_name": call.name, "content": res.content})
                if res.finished:
                    return end("finished", res.summary)
                # A failed COMMAND (exit code 1) is normal work. A failed CALL
                # (unknown tool, bad arguments, sandbox trouble) is the model flailing.
                flailing = not res.ok and "exit_code" not in res.meta
                if flailing:
                    result.tool_errors += 1
                    errors_in_a_row += 1
                else:
                    errors_in_a_row = 0
                key = call.name + json.dumps(call.arguments, sort_keys=True, default=str)
                repeats = repeats + 1 if key == last_call_key else 1
                last_call_key = key

            if errors_in_a_row >= b.max_consecutive_errors:
                return end("too_many_errors")
            if repeats >= b.max_identical_calls:
                return end("stuck_repeating")
            tell([REPEATING] if repeats == b.max_identical_calls - 1 else [])
