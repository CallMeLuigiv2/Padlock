"""The model server, seen from the harness.

`Backend` is the only thing the agent loop knows about the model: "here are the
messages and the tools, give me one turn back". Two implementations:

  OllamaBackend  the real one, streaming over HTTP from a local Ollama
  MockBackend    a scripted fake, so the loop can be tested without a GPU

Everything is standard library. The streaming format is one JSON object per
line (NDJSON); the last object has "done": true and carries the timings.
"""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Protocol
from urllib.parse import urlparse

from .config import ModelConfig


class BackendError(RuntimeError):
    """The server failed or timed out. The turn produced nothing usable."""


class Aborted(RuntimeError):
    """Someone (watchdog, budget, kill switch) asked us to stop mid-turn."""


@dataclass
class TurnMetrics:
    prompt_tokens: int = 0        # tokens in the prompt this turn
    cached_tokens: int = 0        # of those, how many were reused from the KV cache
    prompt_ms: float = 0.0        # time spent on the NOT-cached prompt tokens
    gen_tokens: int = 0           # tokens generated (thinking + answer + tool calls)
    gen_ms: float = 0.0
    load_ms: float = 0.0          # time loading the model (0 when already loaded)
    total_ms: float = 0.0         # server's own total
    ttft_ms: float = 0.0          # client clock: request sent -> first text chunk
    wall_ms: float = 0.0          # client clock: request sent -> last byte
    done_reason: str = ""

    @property
    def gen_tps(self) -> float:
        return self.gen_tokens / (self.gen_ms / 1000) if self.gen_ms > 0 else 0.0

    @property
    def prompt_tps(self) -> float:
        fresh = self.prompt_tokens - self.cached_tokens
        return fresh / (self.prompt_ms / 1000) if self.prompt_ms > 0 and fresh > 0 else 0.0


@dataclass
class ToolCall:
    name: str
    arguments: Any   # whatever the model sent; validated later, never trusted here


@dataclass
class Turn:
    content: str = ""
    thinking: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    metrics: TurnMetrics = field(default_factory=TurnMetrics)

    def as_message(self) -> dict[str, Any]:
        """The assistant message to append to history, exactly as the server gave it.

        Thinking is kept: the model was trained with its earlier reasoning in view
        ("preserve thinking"), and sending back byte-identical history is what
        lets the server reuse its KV cache instead of re-reading the whole prompt.
        """
        msg: dict[str, Any] = {"role": "assistant", "content": self.content}
        if self.thinking:
            msg["thinking"] = self.thinking
        if self.tool_calls:
            msg["tool_calls"] = [
                {"function": {"name": c.name, "arguments": c.arguments}} for c in self.tool_calls
            ]
        return msg


class Backend(Protocol):
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             abort: threading.Event | None = None,
             options: dict[str, Any] | None = None) -> Turn: ...


def _ns_to_ms(value: Any) -> float:
    return float(value or 0) / 1e6


class OllamaBackend:
    def __init__(self, cfg: ModelConfig):
        self.cfg = cfg
        url = urlparse(cfg.host)
        if url.hostname not in ("127.0.0.1", "localhost", "::1"):
            # The harness is for a LOCAL model. A remote host would mean prompts,
            # tool output and project files leaving this PC.
            raise ValueError(f"model host must be local, got {cfg.host!r}")
        self._host = url.hostname
        self._port = url.port or 11434

    # ---- small JSON calls -------------------------------------------------
    def _json(self, method: str, path: str, body: dict | None = None, timeout: float = 30.0) -> Any:
        conn = http.client.HTTPConnection(self._host, self._port, timeout=timeout)
        try:
            payload = json.dumps(body).encode() if body is not None else None
            headers = {"Content-Type": "application/json"} if payload else {}
            conn.request(method, path, body=payload, headers=headers)
            resp = conn.getresponse()
            raw = resp.read()
            if resp.status >= 400:
                raise BackendError(f"{method} {path} -> HTTP {resp.status}: {raw[:300]!r}")
            return json.loads(raw) if raw else {}
        except (OSError, http.client.HTTPException) as exc:
            raise BackendError(f"{method} {path} failed: {exc}") from exc
        finally:
            conn.close()

    def version(self) -> str:
        return self._json("GET", "/api/version").get("version", "?")

    def loaded(self) -> list[dict[str, Any]]:
        """Models currently in memory, with how much of each sits on the GPU."""
        return self._json("GET", "/api/ps").get("models", [])

    def show(self) -> dict[str, Any]:
        return self._json("POST", "/api/show", {"model": self.cfg.model})

    def load(self) -> None:
        """Bring the model into memory with this run's settings, without generating anything.

        A chat request with no messages is Ollama's own way to say "load".
        Raises BackendError if the model server fails to start.
        """
        self._json("POST", "/api/chat", {"model": self.cfg.model, "messages": [], "stream": False,
                                         "think": self.cfg.think, "keep_alive": self.cfg.keep_alive,
                                         "options": dict(self.cfg.options)},
                   timeout=self.cfg.first_byte_timeout_s)

    def unload(self) -> None:
        """Ask the server to drop OUR model from memory now (keep_alive 0)."""
        try:
            self._json("POST", "/api/generate", {"model": self.cfg.model, "keep_alive": 0}, timeout=60)
        except (BackendError, ValueError, OSError):
            pass  # best effort: keep_alive will expire on its own, and our own server is ended anyway

    # ---- one streamed turn ------------------------------------------------
    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             abort: threading.Event | None = None,
             options: dict[str, Any] | None = None,
             on_text: Callable[[str, str], None] | None = None) -> Turn:
        cfg = self.cfg
        opts = {**cfg.options, "num_predict": cfg.max_tokens_per_turn, **(options or {})}
        body: dict[str, Any] = {
            "model": cfg.model,
            "messages": messages,
            "stream": True,
            "think": cfg.think,
            "keep_alive": cfg.keep_alive,
            "options": opts,
        }
        if tools:
            body["tools"] = tools
        payload = json.dumps(body).encode()

        turn = Turn()
        started = time.perf_counter()
        deadline = started + cfg.turn_timeout_s
        first_text_at: float | None = None
        conn = http.client.HTTPConnection(self._host, self._port, timeout=cfg.first_byte_timeout_s)
        # The watchdog aborts a turn by closing this socket from another thread.
        # Ollama stops generating when the client hangs up, so the GPU goes idle.
        stopper = _SocketStopper(conn, abort) if abort is not None else None
        try:
            conn.request("POST", "/api/chat", body=payload, headers={"Content-Type": "application/json"})
            if stopper:
                stopper.start()
            resp = conn.getresponse()
            if resp.status >= 400:
                raise BackendError(f"/api/chat -> HTTP {resp.status}: {resp.read()[:500]!r}")
            if conn.sock is not None:
                conn.sock.settimeout(cfg.stall_timeout_s)
            final: dict[str, Any] | None = None
            for line in resp:
                if abort is not None and abort.is_set():
                    raise Aborted("aborted during generation")
                if time.perf_counter() > deadline:
                    raise BackendError(f"turn exceeded {cfg.turn_timeout_s:.0f}s")
                line = line.strip()
                if not line:
                    continue
                chunk = json.loads(line)
                if not isinstance(chunk, dict):
                    continue
                if "error" in chunk:
                    raise BackendError(f"server error: {chunk['error']}")
                msg = chunk.get("message")
                if not isinstance(msg, dict):
                    msg = {}
                piece_think = msg.get("thinking") or ""
                piece_text = msg.get("content") or ""
                if (piece_think or piece_text or msg.get("tool_calls")) and first_text_at is None:
                    first_text_at = time.perf_counter()
                if piece_think:
                    turn.thinking += piece_think
                    if on_text:
                        on_text("thinking", piece_think)
                if piece_text:
                    turn.content += piece_text
                    if on_text:
                        on_text("content", piece_text)
                for call in msg.get("tool_calls") or []:
                    fn = call.get("function") if isinstance(call, dict) else None
                    if not isinstance(fn, dict):
                        fn = {}
                    args = fn.get("arguments")
                    if isinstance(args, str):
                        # Some servers hand the arguments over as JSON text. They go
                        # back into the history, where the server expects an object.
                        try:
                            parsed = json.loads(args)
                        except ValueError:
                            parsed = None
                        args = parsed if isinstance(parsed, dict) else {"_unreadable": args[:2000]}
                    turn.tool_calls.append(ToolCall(str(fn.get("name", ""))[:200], args))
                if chunk.get("done"):
                    final = chunk
                    break
            if final is None:
                if abort is not None and abort.is_set():
                    raise Aborted("aborted during generation")
                raise BackendError("stream ended without a final 'done' object")
        except (socket.timeout, TimeoutError) as exc:
            raise BackendError(f"server went silent: {exc}") from exc
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if abort is not None and abort.is_set():
                raise Aborted("aborted during generation") from exc
            raise BackendError(f"stream failed: {exc}") from exc
        finally:
            if stopper:
                stopper.finish()
            conn.close()

        ended = time.perf_counter()
        m = turn.metrics
        m.prompt_tokens = int(final.get("prompt_eval_count") or 0)
        m.cached_tokens = int(final.get("prompt_eval_cached_count") or 0)
        m.prompt_ms = _ns_to_ms(final.get("prompt_eval_duration"))
        m.gen_tokens = int(final.get("eval_count") or 0)
        m.gen_ms = _ns_to_ms(final.get("eval_duration"))
        m.load_ms = _ns_to_ms(final.get("load_duration"))
        m.total_ms = _ns_to_ms(final.get("total_duration"))
        m.done_reason = str(final.get("done_reason") or "")
        m.wall_ms = (ended - started) * 1000
        m.ttft_ms = ((first_text_at or ended) - started) * 1000
        return turn


class _SocketStopper:
    """Closes the connection when `abort` is set, so a blocked read wakes up."""

    def __init__(self, conn: http.client.HTTPConnection, abort: threading.Event):
        self._conn, self._abort = conn, abort
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._watch, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def _watch(self) -> None:
        while not self._done.is_set():
            if self._abort.wait(0.25):
                sock = self._conn.sock
                if sock is not None:
                    try:
                        sock.shutdown(socket.SHUT_RDWR)
                    except OSError:
                        pass
                return

    def finish(self) -> None:
        self._done.set()


class MockBackend:
    """Plays back a fixed list of turns. Records what it was sent.

    A script item may also be a function `messages -> Turn`, for tests where the
    fake server must react to what it was sent (token counts that follow the
    real size of the history, for example).
    """

    def __init__(self, script: list[Any]):
        self._script = list(script)
        self.requests: list[list[dict[str, Any]]] = []

    def chat(self, messages: list[dict[str, Any]], tools: list[dict[str, Any]],
             abort: threading.Event | None = None,
             options: dict[str, Any] | None = None, **_: Any) -> Turn:
        self.requests.append(json.loads(json.dumps(messages)))  # deep copy, as sent
        if not self._script:
            raise BackendError("mock script ran out of turns")
        item = self._script.pop(0)
        if isinstance(item, BaseException):      # includes KeyboardInterrupt, for the Ctrl+C tests
            raise item
        if callable(item):
            return item(messages)
        return item
