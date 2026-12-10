"""The flight recorder.

Nobody watches a run live, so the transcript is how you find out afterwards
what happened. One JSON object per line (JSONL), appended and flushed as the
run goes: if the PC loses power you still have everything up to that second.

It is DATA. Model text inside it is escaped by JSON, and `render` spells out
terminal control characters before printing (see textsafe.py), so reading a
transcript can never run anything or repaint your terminal.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any

from .textsafe import visible


class TranscriptFull(RuntimeError):
    """The size budget is spent. The run must stop: a log is not allowed to fill the disk."""


class Transcript:
    def __init__(self, path: Path, max_bytes: int):
        self.path, self.max_bytes = path, max_bytes
        self._fh = open(path, "a", encoding="utf-8", newline="\n")
        self._lock = threading.Lock()   # the watchdog thread writes here too
        self._seq = 0
        self._bytes = 0
        self._t0 = time.monotonic()

    def event(self, kind: str, **data: Any) -> None:
        with self._lock:
            self._seq += 1
            record = {"seq": self._seq, "t": round(time.monotonic() - self._t0, 3),
                      "wall": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, **data}
            line = json.dumps(record, ensure_ascii=True, default=str) + "\n"
            self._bytes += len(line)
            over = self._bytes > self.max_bytes
            if over and kind != "run_end":
                raise TranscriptFull(f"transcript passed {self.max_bytes} bytes")
            self._fh.write(line)
            self._fh.flush()

    def close(self) -> None:
        with self._lock:
            if not self._fh.closed:
                self._fh.close()


def read_events(path: Path) -> list[dict[str, Any]]:
    events = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                try:
                    events.append(json.loads(line))
                except ValueError:
                    continue   # a line cut short by a crash
    return events


def safe_text(text: str, limit: int = 2000) -> str:
    """Model-made text for printing: escape codes and hidden characters are spelled out, long text is cut."""
    cleaned = visible(text)
    if len(cleaned) > limit:
        cleaned = cleaned[: limit // 2] + f"\n   ... [{len(cleaned) - limit} characters cut] ...\n" + cleaned[-limit // 2:]
    return cleaned


def render(path: Path, full: bool = False) -> str:
    """A readable replay of a run for the terminal."""
    limit = 100_000 if full else 1200
    out: list[str] = []
    for e in read_events(path):
        kind = e.get("kind")
        stamp = f"[{e.get('t', 0):8.1f}s]"
        if kind == "run_start":
            out.append(f"{stamp} RUN START  model={safe_text(str(e.get('model')), 120)}  "
                       f"task: {safe_text(str(e.get('task', '')), 400)}")
        elif kind == "turn":
            m = e.get("metrics", {})
            out.append(f"{stamp} TURN {e.get('step')}: prompt {m.get('prompt_tokens')} tok "
                       f"({m.get('cached_tokens')} cached), wrote {m.get('gen_tokens')} tok "
                       f"at {m.get('gen_tps', 0):.1f} tok/s, first text after {m.get('ttft_ms', 0) / 1000:.1f}s")
            if e.get("thinking"):
                out.append("   thinking: " + safe_text(e["thinking"], limit).replace("\n", "\n             "))
            if e.get("content"):
                out.append("   says: " + safe_text(e["content"], limit).replace("\n", "\n         "))
        elif kind == "tool":
            args = safe_text(json.dumps(e.get("arguments"), ensure_ascii=True), 600 if not full else limit)
            mark = "ok " if e.get("ok") else "ERR"
            # The tool NAME is model text too (it may be a name that does not exist).
            out.append(f"{stamp}   -> {safe_text(str(e.get('name')), 80)} {args}")
            out.append(f"      {mark} " + safe_text(str(e.get("result", "")), limit).replace("\n", "\n          "))
        elif kind == "user":
            out.append(f"{stamp} YOU ({e.get('n')}): " + safe_text(str(e.get("text", "")), limit))
        elif kind == "guard_sample":
            continue
        else:
            rest = {k: v for k, v in e.items() if k not in ("seq", "t", "wall", "kind")}
            out.append(f"{stamp} {safe_text(str(kind), 40).upper()}  "
                       + safe_text(json.dumps(rest, ensure_ascii=True), 700))
    return "\n".join(out)
