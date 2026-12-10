#!/usr/bin/env python3
"""Runs INSIDE the sandbox container, after the model has been stopped.

Writes the files of /work to stdout as one tar archive, with a budget.

Why not simply `tar -c /work`: the model wrote /work, so it decides how big
that archive is. A file can CLAIM to be 100 GB while using no space (a "sparse"
file), and two million tiny files are also possible. Either would make the copy
fail, and a model that can make the copy fail can erase the record of what it
changed. So this script chooses what goes into the archive, in this order:

  1. the files that were in your project when it was copied in (their names
     arrive on stdin), so a change to one of YOUR files is always reported
  2. everything else, smallest first, so source files come before junk

and stops adding files when the budget is spent. What was left out is counted
and reported on stderr as one line of JSON.

Request (JSON on stdin):
  {"first": [names], "max_file": bytes, "max_total": bytes, "max_files": count}
"""
import io
import json
import os
import stat
import sys
import tarfile

WORK = "/work"
SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".mypy_cache", ".check"}
MAX_WALK = 2_000_000          # files AND folders looked at, whatever the model created


def scan(root):
    """({relative name with '/': size} for every ordinary file under root, whether the walk was cut short).

    Links are not followed. A walk that was cut short has NOT seen every file,
    so the caller must say so: a file that was not reached would otherwise be
    reported as deleted.
    """
    sizes = {}
    walked = 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        walked += 1                   # a tree of a million empty folders must hit the limit too
        if walked > MAX_WALK:
            return sizes, True
        for name in files:
            walked += 1
            if walked > MAX_WALK:
                return sizes, True
            full = os.path.join(folder, name)
            try:
                st = os.lstat(full)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                sizes[os.path.relpath(full, root).replace(os.sep, "/")] = st.st_size
    return sizes, False


def plan(sizes, first, max_file, max_total, max_files):
    """(names to write in order, names left out). Your files first, then smallest first."""
    order = [n for n in first if n in sizes]
    chosen = set(order)
    order += sorted((n for n in sizes if n not in chosen), key=lambda n: (sizes[n], n))
    take, leave, total = [], [], 0
    for name in order:
        size = sizes[name]
        if size > max_file or total + size > max_total or len(take) >= max_files:
            leave.append(name)
        else:
            take.append(name)
            total += size
    return take, leave


def read_whole(root, name, size):
    """The bytes of one file, or OSError if it is not an ordinary file of that size inside root."""
    full = os.path.join(root, name.replace("/", os.sep))
    real_root = os.path.realpath(root)
    # The real location must still be inside the workspace: a folder may have
    # been swapped for a link that points somewhere else.
    if os.path.commonpath([os.path.realpath(full), real_root]) != real_root:
        raise OSError("outside the workspace")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(full, flags), "rb") as fh:
        st = os.fstat(fh.fileno())
        if not stat.S_ISREG(st.st_mode) or st.st_size != size:
            raise OSError("changed while being read")
        # Read first, write after: a short read must never leave half a file in
        # the archive and break everything behind it.
        data = fh.read(size + 1)
        if len(data) != size:
            raise OSError("changed while being read")
        return data, st


def export(root, request, out):
    """Write the archive to `out`. Returns the report."""
    sizes, walk_cut = scan(root)
    take, leave = plan(sizes, [n for n in request.get("first", []) if isinstance(n, str)],
                       int(request["max_file"]), int(request["max_total"]), int(request["max_files"]))
    report = {"seen": len(sizes), "written": 0, "bytes": 0, "errors": 0, "walk_cut": walk_cut}
    with tarfile.open(fileobj=out, mode="w|", format=tarfile.GNU_FORMAT) as tar:
        for name in take:
            try:
                data, st = read_whole(root, name, sizes[name])
            except (OSError, ValueError):
                report["errors"] += 1
                leave.append(name)
                continue
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), st.st_mode & 0o777, int(st.st_mtime)
            tar.addfile(info, io.BytesIO(data))
            report["written"] += 1
            report["bytes"] += len(data)
    report["left_out"] = len(leave)
    report["left_out_bytes"] = sum(sizes[n] for n in leave)
    report["left_out_names"] = leave[:200]
    return report


def main():
    request = json.loads(sys.stdin.buffer.read(8_000_000))
    report = export(WORK, request, sys.stdout.buffer)
    sys.stdout.buffer.flush()
    # Names may hold bytes that are not valid text; ensure_ascii keeps the line printable.
    sys.stderr.write("\nPADDOCK-EXPORT " + json.dumps(report, ensure_ascii=True) + "\n")


if __name__ == "__main__":
    main()
