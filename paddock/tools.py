"""The tools the model may call, and the gate every call passes through.

A tool call from the model is untrusted text. Before anything runs it is:
  1. matched against a known tool name,
  2. checked field by field against that tool's schema (types, required
     fields, size limits, no surprise fields),
  3. turned into a plain data request for the sandbox helper.

Nothing the model writes is ever placed on a host command line.

The tool list is short on purpose. Every tool's description is part of the
prompt on every turn, and a small model picks better from six clear tools
than from twenty. `bash` covers everything else.
"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .backend import ToolCall
from .config import SandboxConfig
from .sandbox import Sandbox, SandboxError

SEVERITIES = ["info", "low", "medium", "high", "critical"]
MAX_FINDINGS = 200


def _tool(name: str, description: str, properties: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {"type": "function", "function": {
        "name": name, "description": description,
        "parameters": {"type": "object", "properties": properties, "required": required},
    }}


def tool_specs(cfg: SandboxConfig) -> list[dict[str, Any]]:
    """Built once per run and never reordered: a stable prompt prefix stays cached."""
    return [
        _tool("bash",
              "Run a bash command in /work inside the sandbox and get its exit code and output. "
              "Long output is cut in the middle; send it to a file and read the part you need. "
              "To keep a process running after the command returns, start it with: "
              "nohup CMD > /tmp/name.log 2>&1 &",
              {"command": {"type": "string", "maxLength": 20000, "description": "The bash command line."},
               "timeout_s": {"type": "integer", "minimum": 1, "maximum": cfg.max_tool_timeout_s,
                             "description": f"Time limit in seconds. Default {cfg.tool_timeout_s}."}},
              ["command"]),
        _tool("read_file",
              "Read a text file with line numbers. Paths are relative to /work unless they start with /.",
              {"path": {"type": "string", "maxLength": 1000},
               "start_line": {"type": "integer", "minimum": 1, "description": "First line to show. Default 1."},
               "max_lines": {"type": "integer", "minimum": 1, "maximum": 2000,
                             "description": "How many lines to show. Default 400."}},
              ["path"]),
        _tool("write_file",
              "Create a file or replace its whole content. Parent folders are created.",
              {"path": {"type": "string", "maxLength": 1000},
               "content": {"type": "string", "maxLength": cfg.max_file_bytes}},
              ["path", "content"]),
        _tool("edit_file",
              "Replace one exact piece of text in a file. old_text must appear exactly once, "
              "so include enough surrounding lines to make it unique.",
              {"path": {"type": "string", "maxLength": 1000},
               "old_text": {"type": "string", "maxLength": 50000},
               "new_text": {"type": "string", "maxLength": 50000}},
              ["path", "old_text", "new_text"]),
        _tool("report_finding",
              "Record one bug or security problem you confirmed. One call per problem.",
              {"title": {"type": "string", "maxLength": 200},
               "severity": {"type": "string", "enum": SEVERITIES},
               "location": {"type": "string", "maxLength": 500, "description": "file:line or function."},
               "evidence": {"type": "string", "maxLength": 6000,
                            "description": "What you ran and what you saw."},
               "reproduce": {"type": "string", "maxLength": 6000,
                             "description": "Exact steps or commands to trigger it."}},
              ["title", "severity", "location", "evidence"]),
        _tool("finish",
              "End the task. Call this when the work is done or you cannot do more.",
              {"summary": {"type": "string", "maxLength": 12000,
                           "description": "What you did, what you verified, what is still open."}},
              ["summary"]),
    ]


def validate(schema: dict[str, Any], args: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Check arguments against a tool's schema. Returns (clean args, None) or (None, why)."""
    if isinstance(args, str):
        # Some servers hand the arguments over as a JSON string.
        try:
            args = json.loads(args)
        except ValueError:
            return None, "arguments are not valid JSON"
    if not isinstance(args, dict):
        return None, "arguments must be a JSON object"
    props: dict[str, Any] = schema.get("properties", {})
    extra = sorted(set(args) - set(props))
    if extra:
        return None, f"unknown argument(s): {', '.join(extra)}. Allowed: {', '.join(props)}"
    clean: dict[str, Any] = {}
    for name in schema.get("required", []):
        if name not in args or args[name] is None:
            return None, f"missing required argument: {name}"
    for name, value in args.items():
        if value is None:
            continue
        rule = props[name]
        kind = rule["type"]
        if kind == "string":
            if not isinstance(value, str):
                return None, f"{name} must be a string"
            if len(value) > rule.get("maxLength", 1_000_000):
                return None, f"{name} is too long ({len(value)} characters, limit {rule['maxLength']})"
            if "enum" in rule and value not in rule["enum"]:
                return None, f"{name} must be one of: {', '.join(rule['enum'])}"
        elif kind == "integer":
            if isinstance(value, str):
                try:
                    value = int(value.strip())      # models often send "120" for 120
                except ValueError:
                    pass                            # "--5", "²", "ten": rejected just below
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            if isinstance(value, bool) or not isinstance(value, int):
                return None, f"{name} must be a whole number"
            if "minimum" in rule and value < rule["minimum"]:
                return None, f"{name} must be at least {rule['minimum']}"
            if "maximum" in rule and value > rule["maximum"]:
                return None, f"{name} must be at most {rule['maximum']}"
        clean[name] = value
    return clean, None


@dataclass
class ToolResult:
    ok: bool
    content: str                      # exactly what the model will read
    meta: dict[str, Any] = field(default_factory=dict)
    finished: bool = False
    summary: str = ""


class Toolbox:
    def __init__(self, sandbox: Sandbox, cfg: SandboxConfig, findings_path: Path, num_ctx: int | None = None,
                 exclude: tuple[str, ...] = ()):
        """`exclude` names tools this session does not offer (chat has no `finish`)."""
        self.sandbox, self.cfg, self.findings_path = sandbox, cfg, findings_path
        # One tool answer may use at most about a sixth of the context window
        # (3.5 characters is roughly one token). Without this, three big file
        # reads in a row could be larger than the whole window.
        self.out_cap = cfg.max_output_bytes
        if num_ctx:
            self.out_cap = min(cfg.max_output_bytes, max(2000, int(num_ctx * 3.5 / 6)))
        self.specs = [s for s in tool_specs(cfg) if s["function"]["name"] not in exclude]
        self._schemas = {s["function"]["name"]: s["function"]["parameters"] for s in self.specs}
        self.findings = 0
        self._abort: threading.Event | None = None
        self._time_left_s: float | None = None

    def execute(self, call: ToolCall, abort: threading.Event | None = None,
                time_left_s: float | None = None) -> ToolResult:
        """Check one tool call and run it. The only exception this lets out is SandboxError.

        `abort` lets the watchdog stop a command that is still running;
        `time_left_s` is what remains of the run's time budget, so a command
        can never be given longer than the run itself has left.
        """
        schema = self._schemas.get(call.name)
        if schema is None:
            return ToolResult(False, f"error: there is no tool named {str(call.name)[:80]!r}. "
                                     f"Tools: {', '.join(self._schemas)}", {"reason": "unknown_tool"})
        args, problem = validate(schema, call.arguments)
        if args is None:
            return ToolResult(False, f"error: bad arguments for {call.name}: {problem}",
                              {"reason": "bad_arguments"})
        self._abort, self._time_left_s = abort, time_left_s
        started = time.perf_counter()
        try:
            result: ToolResult = getattr(self, "_" + call.name)(args)
        except SandboxError:
            raise
        except (TypeError, ValueError, KeyError, AttributeError, OSError) as exc:
            # The answer is written inside the box, where the model's own
            # processes run too, so it may be nonsense. Nonsense is an error
            # for the model to read, never a crash of the harness.
            result = ToolResult(False, f"error: the tool's answer could not be used ({type(exc).__name__})",
                                {"reason": "bad_answer"})
        result.meta["host_ms"] = round((time.perf_counter() - started) * 1000, 1)
        return result

    def _call(self, request: dict[str, Any], timeout_s: float) -> dict[str, Any]:
        return self.sandbox.call(request, timeout_s, self._abort)

    # ---- tools that run in the sandbox ----------------------------------------
    def _bash(self, a: dict[str, Any]) -> ToolResult:
        timeout = int(a.get("timeout_s") or self.cfg.tool_timeout_s)
        if self._time_left_s is not None:
            timeout = max(1, min(timeout, int(self._time_left_s)))
        r = self._call({"op": "bash", "cmd": a["command"], "timeout_s": timeout,
                        "max_output": self.out_cap}, timeout)
        if not r.get("ok"):
            return ToolResult(False, "error: " + str(r.get("error", "command failed"))[:2000], {})
        output = str(r.get("output", ""))[: self.out_cap + 200]
        seconds = float(r.get("duration_ms") or 0) / 1000
        if r.get("timed_out"):
            head = f"TIMED OUT after {timeout}s and was killed."
        else:
            head = f"exit code {r.get('exit_code')} ({seconds:.1f}s)"
        meta = {k: r.get(k) for k in ("exit_code", "timed_out", "total_bytes", "omitted_bytes", "duration_ms")}
        ok = not r.get("timed_out") and r.get("exit_code") == 0
        return ToolResult(ok, head + ("\n" + output if output else "\n(no output)"), meta)

    def _read_file(self, a: dict[str, Any]) -> ToolResult:
        r = self._call({"op": "read", "path": a["path"], "start_line": a.get("start_line"),
                        "max_lines": a.get("max_lines"), "max_bytes": self.out_cap}, 30)
        if not r.get("ok"):
            return ToolResult(False, "error: " + str(r.get("error"))[:1000], {})
        text = str(r.get("text", ""))[: self.out_cap + 4000]
        more = "+" if r.get("scan_stopped") else ""      # a huge file: counting stopped early
        note = f"[lines {r.get('first_line')}-{r.get('last_line')} of {r.get('total_lines')}{more}]"
        if r.get("cut"):
            note += " (more lines exist: call again with start_line)"
        return ToolResult(True, note + "\n" + text, {"total_lines": r.get("total_lines")})

    def _write_file(self, a: dict[str, Any]) -> ToolResult:
        size = len(a["content"].encode("utf-8", "replace"))
        if size > self.cfg.max_file_bytes:
            return ToolResult(False, f"error: content is {size} bytes, the limit is {self.cfg.max_file_bytes}. "
                                     "Write the file in parts, or generate it with a command.", {})
        r = self._call({"op": "write", "path": a["path"], "content": a["content"]}, 30)
        if not r.get("ok"):
            return ToolResult(False, "error: " + str(r.get("error"))[:1000], {})
        verb = "created" if r.get("created") else "replaced"
        return ToolResult(True, f"{verb} {r.get('path')} ({r.get('bytes')} bytes)", {"bytes": r.get("bytes")})

    def _edit_file(self, a: dict[str, Any]) -> ToolResult:
        r = self._call({"op": "edit", "path": a["path"], "old": a["old_text"], "new": a["new_text"]}, 30)
        if not r.get("ok"):
            return ToolResult(False, "error: " + str(r.get("error"))[:1000], {})
        return ToolResult(True, f"edited {r.get('path')} at line {r.get('line')}", {})

    # ---- tools that stay on the host (pure data, never executed) -----------------
    def _report_finding(self, a: dict[str, Any]) -> ToolResult:
        if self.findings >= MAX_FINDINGS:
            return ToolResult(False, f"error: the limit of {MAX_FINDINGS} findings is reached", {})
        self.findings += 1
        record = {"n": self.findings, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), **a}
        with open(self.findings_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(record, ensure_ascii=True) + "\n")
        return ToolResult(True, f"finding #{self.findings} recorded", {"finding": self.findings})

    def _finish(self, a: dict[str, Any]) -> ToolResult:
        return ToolResult(True, "finished", {}, finished=True, summary=a["summary"])
