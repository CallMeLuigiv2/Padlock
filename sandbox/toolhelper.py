#!/usr/bin/env python3
"""Runs INSIDE the sandbox container. One request in (JSON on stdin), one answer out.

The harness on the host never builds a shell command line out of model text.
It sends the model's request here as data, and this file does the work as the
unprivileged `agent` user. It lives in /opt/paddock, which is owned by root on a
read-only filesystem, so the model cannot rewrite it.

Why the limits are enforced HERE as well as on the host:
  - output cap: a command that prints 10 GB must not travel through the pipe
    to the host at all. We keep the first and last part and count the rest.
  - time limit: we kill the whole process group, which the host cannot do
    from outside without destroying the container.

The answer is only ever treated as text for the model to read. The host does not
trust it (a model command could, in principle, tamper with this process, since
both run as the same user).

A command that hits its time limit loses its whole process group. A process
that deliberately left the group (setsid, nohup ... &) is a background service
and stays, until the harness asks for a `reset` or the box is destroyed.
"""
import json
import os
import selectors
import signal
import stat
import subprocess
import sys
import time

WORK = "/work"
MAX_REQUEST = 8_000_000      # bytes of JSON in one request
MAX_LINE = 2000              # bytes of one line that read_file will show
MAX_SCAN = 64_000_000        # bytes read_file will look through to count lines
MAX_EDIT = 2_000_000         # bytes: larger files are edited with commands, not edit_file
ENV = {
    "PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
    "HOME": "/home/agent",
    "USER": "agent",
    "LANG": "C.UTF-8",
    "TERM": "dumb",
    "PAGER": "cat",
    "GIT_PAGER": "cat",
    "PYTHONUNBUFFERED": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "TMPDIR": "/tmp",
}


def resolve(path):
    if not isinstance(path, str) or not path or "\0" in path:
        raise ValueError("path must be a non-empty string")
    return os.path.normpath(path if os.path.isabs(path) else os.path.join(WORK, path))


def op_bash(req):
    cmd = req["cmd"]
    timeout = float(req["timeout_s"])
    cap = int(req["max_output"])
    half = max(cap // 2, 256)
    start = time.monotonic()
    proc = subprocess.Popen(
        ["/bin/bash", "-c", cmd], cwd=WORK, env=ENV,
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        start_new_session=True,   # own process group, so one kill reaches every child
    )
    fd = proc.stdout.fileno()
    os.set_blocking(fd, False)
    sel = selectors.DefaultSelector()
    sel.register(fd, selectors.EVENT_READ)
    head, tail, total = bytearray(), bytearray(), 0
    timed_out, exited_at = False, None
    while True:
        now = time.monotonic()
        if now - start > timeout:
            timed_out = True
            break
        if exited_at is None and proc.poll() is not None:
            exited_at = now
        # The command is done but something it started in the background still
        # holds the output pipe open. Do not wait for that forever.
        if exited_at is not None and now - exited_at > 0.5:
            break
        if not sel.select(0.1):
            continue
        try:
            data = os.read(fd, 65536)
        except BlockingIOError:
            continue
        if not data:
            break
        total += len(data)
        room = half - len(head)
        if room > 0:
            head += data[:room]
            data = data[room:]
        if data:
            tail += data
            if len(tail) > half:
                del tail[: len(tail) - half]
    if timed_out:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        code = proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        code = None
    omitted = total - len(head) - len(tail)
    text = head.decode("utf-8", "replace")
    if omitted > 0:
        text += "\n[... %d bytes of output not shown ...]\n" % omitted
    text += tail.decode("utf-8", "replace")
    return {
        "exit_code": code, "timed_out": timed_out, "output": text,
        "total_bytes": total, "omitted_bytes": max(omitted, 0),
        "duration_ms": int((time.monotonic() - start) * 1000),
    }


def regular_file(path):
    """Size of an ordinary file. Pipes, devices and folders are refused: opening a pipe would hang."""
    st = os.stat(path)
    if stat.S_ISDIR(st.st_mode):
        raise ValueError("%s is a directory (use bash: ls)" % path)
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("%s is not an ordinary file (it is a pipe, a socket or a device)" % path)
    return st.st_size


def op_read(req):
    path = resolve(req["path"])
    start_line = max(int(req.get("start_line") or 1), 1)
    max_lines = max(int(req.get("max_lines") or 400), 1)
    max_bytes = int(req["max_bytes"])
    size = regular_file(path)
    with open(path, "rb") as fh:
        if b"\0" in fh.read(8192):
            raise ValueError("%s looks like a binary file (%d bytes)" % (path, size))
        fh.seek(0)
        lines, used, total_lines, scanned = [], 0, 0, 0
        cut = scan_stopped = False
        line_start = True
        while True:
            # Never more than MAX_LINE bytes in memory at once: a file can be one
            # single "line" of several gigabytes.
            raw = fh.readline(MAX_LINE)
            if not raw:
                break
            scanned += len(raw)
            if scanned > MAX_SCAN:
                scan_stopped = cut = True
                break
            first_piece, line_start = line_start, raw.endswith(b"\n")
            if not first_piece:
                continue                     # the rest of an over-long line
            total_lines += 1
            if total_lines < start_line or cut:
                continue
            if len(lines) >= max_lines or used + len(raw) > max_bytes:
                cut = True
                continue
            used += len(raw)
            text = raw.decode("utf-8", "replace").rstrip("\n")
            if not line_start and len(raw) >= MAX_LINE:
                text += " [... rest of this long line not shown ...]"
            lines.append("%6d\t%s" % (total_lines, text))
    return {
        "text": "\n".join(lines), "total_lines": total_lines, "size": size, "scan_stopped": scan_stopped,
        "first_line": start_line, "last_line": start_line + len(lines) - 1, "cut": cut,
    }


def op_write(req):
    path = resolve(req["path"])
    data = req["content"].encode("utf-8")
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    existed = os.path.lexists(path)
    if existed and not os.path.isfile(path):
        raise ValueError("%s exists and is not an ordinary file; remove it first" % path)
    with open(path, "wb") as fh:
        fh.write(data)
    return {"path": path, "bytes": len(data), "created": not existed}


def op_edit(req):
    path = resolve(req["path"])
    old, new = req["old"], req["new"]
    if not old:
        raise ValueError("old_text is empty; to create or replace a whole file use write_file")
    if regular_file(path) > MAX_EDIT:
        raise ValueError("%s is too large for edit_file (limit %d bytes); change it with a command" % (path, MAX_EDIT))
    with open(path, "r", encoding="utf-8", newline="") as fh:
        text = fh.read()
    count = text.count(old)
    if count != 1:
        raise ValueError(
            "old_text must appear exactly once in %s, found %d time(s). "
            "Include more surrounding lines to make it unique." % (path, count))
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text.replace(old, new, 1))
    line = text[: text.index(old)].count("\n") + 1
    return {"path": path, "line": line}


def keepalive_pid():
    """The container's own `sleep`: of the children of PID 1, the one that started FIRST.

    Not found by name. A model process may call itself anything, but it cannot
    have started before the container did.
    """
    best = None
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            with open("/proc/%s/stat" % name) as fh:
                fields = fh.read().rsplit(")", 1)[1].split()
            ppid, started = int(fields[1]), int(fields[19])
        except (OSError, ValueError, IndexError):
            continue
        if ppid == 1 and (best is None or (started, int(name)) < best):
            best = (started, int(name))
    if best is None:
        raise RuntimeError("cannot find the container's keep-alive process")
    return best[1]


def op_reset(_req):
    """Kill every process in the box except this helper, its parents, PID 1 and the keep-alive."""
    keep, pid = {1, keepalive_pid()}, os.getpid()
    while pid > 1:
        keep.add(pid)
        try:
            with open("/proc/%d/stat" % pid) as fh:
                pid = int(fh.read().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            break
    killed = 0
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) in keep:
            continue
        try:
            os.kill(int(name), signal.SIGKILL)
            killed += 1
        except (OSError, ValueError):
            continue
    return {"killed": killed}


OPS = {"bash": op_bash, "read": op_read, "write": op_write, "edit": op_edit, "reset": op_reset}


def main():
    try:
        raw = sys.stdin.buffer.read(MAX_REQUEST + 1)
        if len(raw) > MAX_REQUEST:
            raise ValueError("request is larger than %d bytes" % MAX_REQUEST)
        req = json.loads(raw)
        result = {"ok": True, **OPS[req["op"]](req)}
    except Exception as exc:  # every failure becomes an answer the model can read
        result = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
    sys.stdout.write(json.dumps(result))


if __name__ == "__main__":
    main()
