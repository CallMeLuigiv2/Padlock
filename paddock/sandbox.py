"""The model's box, seen from the host.

The box is one Docker container. The model's commands run inside it; the harness
(this file) stays outside and only ever passes DATA across the wall:

  host  --JSON request-->  toolhelper.py in the container  --JSON answer-->  host

What the container is NOT given is the whole point:
  no network, no host folders, no root, no Linux capabilities, no way to gain
  privileges, a read-only system, and hard ceilings on RAM, CPU, process count
  and disk (the writable folders are RAM-backed with a fixed size).

Files go in and out as tar streams. The host never unpacks a tar that came out
of the box: it reads members one at a time, with a size limit on every step,
and writes a text diff.
"""
from __future__ import annotations

import difflib
import fnmatch
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import threading
import time
from pathlib import Path
from typing import Any, Protocol

from .config import SandboxConfig, size_bytes
from .textsafe import visible
from .winjob import NO_CTRL_C, OWN_CONSOLE

HELPER = "/opt/paddock/toolhelper.py"
EXPORTER = "/opt/paddock/exporter.py"
RUN_LABEL = "paddock=run"      # boxes of real runs
TEST_LABEL = "paddock=test"    # boxes of the attack tests (a run never sweeps these)

# Never copied into the box, even though it has no network: fewer secrets in
# reach means fewer ways for one to end up in a transcript or a patch.
IMPORT_SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache",
                    ".pytest_cache", ".ruff_cache", ".tox", ".idea", ".vs", ".ssh", ".aws",
                    ".gnupg", ".azure", ".kube", "target", "dist", "build"}
IMPORT_SKIP_FILES = [".env", ".env.*", "*.pem", "*.key", "*.pfx", "*.p12", "*.ppk", "*.jks", "*.keystore",
                     "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*", "*.kdbx", "credentials*.json",
                     "secrets.*", "*.tfstate", "*.sqlite-wal", ".netrc", ".npmrc", ".pypirc", ".pgpass",
                     ".git-credentials"]
EXPORT_SKIP_PARTS = {".git", "__pycache__", ".pytest_cache", "node_modules", ".mypy_cache", ".check"}
MAX_IMPORT_FILE = 20_000_000
MAX_IMPORT_FILES = 20_000

# Limits on bringing the workspace back out and turning it into a diff. Every
# one exists because the workspace is written by the model: without them a few
# commands in the box could make the HOST use tens of GB of RAM or disk.
MAX_EXPORT_FILE = 64_000_000   # bytes: a bigger file is left in the box and reported
MAX_EXPORT_FILES = 50_000      # files in the archive
MAX_DIFF_FILE = 200_000        # bytes per side for a file to be diffed line by line
MAX_DIFF_LINES = 4_000         # lines per side
MAX_PATCH_BYTES = 4_000_000    # size of changes.patch
MAX_LISTED = 2_000             # names per list in summary.json
DIFF_TIME_S = 60.0


class SandboxError(RuntimeError):
    """The box could not do what was asked (it may be gone)."""


class Sandbox(Protocol):
    def call(self, request: dict[str, Any], timeout_s: float,
             abort: threading.Event | None = None) -> dict[str, Any]: ...


def _run_bounded(args: list[str], stdin: bytes | Path | None, timeout_s: float, max_out: int,
                 abort: threading.Event | None = None) -> tuple[int | None, bytes, bool]:
    """Run a host command, keep at most `max_out` bytes of its stdout, never hang.

    Returns (exit code, or None when it was killed for time or abort; stdout; overflowed).
    Input is written by its own thread, so a child that stops reading cannot
    block us before the clock starts.
    """
    # NO_CTRL_C: a Ctrl+C in the console ends the harness's work, not this
    # child behind its back. The loop below sees the Ctrl+C within 0.2 s and
    # kills the child itself.
    proc = subprocess.Popen(args, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_CTRL_C)
    out, err = bytearray(), bytearray()
    overflow = threading.Event()

    def pump(stream: Any, sink: bytearray, limit: int) -> None:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                return
            room = limit - len(sink)
            if room > 0:
                sink.extend(chunk[:room])
            if len(chunk) > room:
                overflow.set()   # keep reading so the child never blocks; drop the bytes

    def feed() -> None:
        assert proc.stdin is not None
        try:
            if isinstance(stdin, Path):
                with open(stdin, "rb") as fh:
                    while chunk := fh.read(1 << 20):
                        proc.stdin.write(chunk)
            elif stdin is not None:
                proc.stdin.write(stdin)
            proc.stdin.close()
        except OSError:
            pass                 # the child went away; wait() below reports how

    threads = [threading.Thread(target=pump, args=(proc.stdout, out, max_out), daemon=True),
               threading.Thread(target=pump, args=(proc.stderr, err, 8192), daemon=True)]
    if stdin is not None:
        threads.append(threading.Thread(target=feed, daemon=True))
    for t in threads:
        t.start()
    deadline = time.monotonic() + timeout_s
    code: int | None = None
    try:
        while True:
            try:
                code = proc.wait(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() > deadline or (abort is not None and abort.is_set()):
                    proc.kill()
                    proc.wait()
                    code = None
                    break
    except BaseException:
        proc.kill()              # Ctrl+C while waiting: do not leave the child behind
        raise
    for t in threads:
        t.join(timeout=5)
    if code not in (0, None) and not out:
        out.extend(err)
    return code, bytes(out), overflow.is_set()


# Runs as its own small process. It waits for its input pipe to close, which
# happens when the harness exits FOR ANY REASON, and then removes the box.
_REAPER = ("import subprocess, sys\n"
           "try:\n    sys.stdin.buffer.read()\nexcept BaseException:\n    pass\n"
           "subprocess.run([sys.argv[1], 'rm', '-f', sys.argv[2]], capture_output=True)\n")


class DockerSandbox:
    def __init__(self, cfg: SandboxConfig, name: str, docker: str = "docker", lifetime_s: int = 7200,
                 label: str = RUN_LABEL):
        self.cfg, self.name, self.docker, self.label = cfg, name, docker, label
        # The box's main process is `sleep <lifetime>`. If nobody comes back to
        # remove the box, it still ends by itself.
        self.lifetime_s = lifetime_s
        self.started = False
        self._reaper: subprocess.Popen[bytes] | None = None

    # ---- the wall -----------------------------------------------------------
    def run_args(self) -> list[str]:
        """The full `docker run` line. Every flag is one safety decision."""
        c = self.cfg
        owner = "uid=1000,gid=1000"
        return [
            self.docker, "run", "--detach", "--name", self.name,
            "--label", self.label,
            "--pull", "never",                         # a missing image is an error, never a download
            "--network", "none",                       # no network card at all, only loopback
            "--cap-drop", "ALL",                       # no kernel privileges, even for root
            "--security-opt", "no-new-privileges",     # setuid programs cannot raise privileges
            "--user", "1000:1000",                     # an ordinary user, never root
            "--read-only",                             # the system files cannot be changed
            "--pids-limit", str(c.pids),               # a fork bomb stops here
            "--memory", c.memory, "--memory-swap", c.memory,   # RAM ceiling, and no swap on top
            "--cpus", str(c.cpus),                     # CPU ceiling
            "--ulimit", "core=0",                      # no core dump files
            "--ulimit", "nofile=4096:4096",
            "--ipc", "private",
            "--shm-size", "32m",
            "--init",                                  # a tiny PID 1 that reaps dead processes
            "--hostname", "sandbox",
            "--workdir", "/work",
            # The only writable places. They live in RAM, count against --memory,
            # and each has a fixed size: the box cannot fill the real disk.
            "--tmpfs", f"/work:rw,exec,nosuid,nodev,size={c.work_size},{owner},mode=0755",
            "--tmpfs", f"/tmp:rw,exec,nosuid,nodev,size={c.tmp_size},{owner},mode=1777",
            "--tmpfs", f"/home/agent:rw,exec,nosuid,nodev,size={c.home_size},{owner},mode=0755",
            c.image, "sleep", str(self.lifetime_s),
        ]

    def _docker(self, args: list[str], timeout_s: float = 60.0, stdin: bytes | Path | None = None,
                max_out: int = 200_000, abort: threading.Event | None = None) -> tuple[int | None, bytes, bool]:
        return _run_bounded([self.docker, *args], stdin, timeout_s, max_out, abort)

    def start(self) -> None:
        self.started = True       # set first: whatever happens next, destroy() will remove the box
        try:
            code, out, _ = _run_bounded(self.run_args(), None, 120.0, 4000)
        except BaseException:
            self.destroy()
            raise
        if code != 0:
            self.destroy()
            raise SandboxError(f"could not start the sandbox: {out.decode('utf-8', 'replace')[:500]}")
        self._start_reaper()

    def _start_reaper(self) -> None:
        """A helper process that removes the box if the harness dies without doing it."""
        # Ctrl+C in our console must not reach it (new process group), and neither
        # must the closing of the console window (a console of its own, without a window).
        flags = OWN_CONSOLE
        try:
            self._reaper = subprocess.Popen([sys.executable, "-c", _REAPER, self.docker, self.name],
                                            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                            stderr=subprocess.DEVNULL, creationflags=flags)
        except OSError:
            self._reaper = None   # the box still has its own lifetime as a second line

    def alive(self) -> bool:
        code, out, _ = self._docker(["inspect", "-f", "{{.State.Running}}", self.name], 20.0)
        return code == 0 and out.strip() == b"true"

    def destroy(self) -> bool:
        """Remove the box. Returns False if Docker did not confirm it."""
        if not self.started:
            return True
        code, out, _ = self._docker(["rm", "-f", self.name], 60.0)
        gone = code == 0 or b"No such container" in out
        if gone:
            self.started = False
        reaper, self._reaper = self._reaper, None
        if reaper is not None and reaper.stdin is not None:
            try:
                reaper.stdin.close()      # it now runs its own `rm -f` (nothing left to do) and exits
            except OSError:
                pass
        return gone

    # ---- one tool request -----------------------------------------------------
    def call(self, request: dict[str, Any], timeout_s: float,
             abort: threading.Event | None = None) -> dict[str, Any]:
        """Send one request to the helper in the box. Raises SandboxError if the box fails.

        `python3 -I` is Python's isolated mode: it ignores environment variables
        and per-user start-up files, so nothing the model left in its home
        folder runs inside the helper.
        """
        payload = json.dumps(request, ensure_ascii=False).encode("utf-8", "replace")
        code, out, overflow = self._docker(
            ["exec", "-i", self.name, "python3", "-I", HELPER], timeout_s + 15.0, payload,
            max_out=self.cfg.max_output_bytes * 6 + self.cfg.max_file_bytes * 2 + 65536, abort=abort)
        if code is None:
            # Out of time, or the run was told to stop. Kill what the model
            # started in the box; the files stay.
            aborted = abort is not None and abort.is_set()
            try:
                self.reset()
            except SandboxError:
                if not aborted:
                    raise
            if aborted:
                return {"ok": False, "error": "stopped: the run is being ended by the harness"}
            return {"ok": False, "error": f"the command did not return within {timeout_s:.0f}s and was killed"}
        if overflow:
            return {"ok": False, "error": "tool produced an oversized answer; it was dropped"}
        try:
            answer = json.loads(out)
        except ValueError:
            if not self.alive():
                raise SandboxError("the sandbox is gone")
            return {"ok": False, "error": "tool gave no readable answer: " + out[:300].decode("utf-8", "replace")}
        if not isinstance(answer, dict):
            return {"ok": False, "error": "tool gave a malformed answer"}
        return answer

    def reset(self) -> None:
        """Kill every process the model started. If even that fails, the box is lost."""
        code, _, _ = self._docker(["exec", "-i", self.name, "python3", "-I", HELPER], 20.0,
                                  json.dumps({"op": "reset"}).encode())
        if code != 0:
            self._docker(["kill", self.name], 30.0)
            raise SandboxError("the sandbox stopped answering and was killed")

    # ---- files in ---------------------------------------------------------------
    def import_tree(self, src: Path, baseline_tar: Path, dest: str = "/work") -> dict[str, Any]:
        """Copy a project folder into the box (/work by default). Secrets, caches and links are left out."""
        src = src.resolve()
        if not src.is_dir():
            raise SandboxError(f"{src} is not a folder")
        budget = int(size_bytes(self.cfg.work_size) * 0.8)     # leave room to work in
        skipped: list[str] = []
        count = total = 0
        try:
            with tarfile.open(baseline_tar, "w") as tar:
                for root, dirs, files in os.walk(src):
                    dirs[:] = sorted(d for d in dirs
                                     if d not in IMPORT_SKIP_DIRS and not _is_link(Path(root) / d))
                    for name in sorted(files):
                        full = Path(root) / name
                        rel = full.relative_to(src).as_posix()
                        if _is_link(full) or not full.is_file():
                            skipped.append(rel + "  (link or special file)")
                            continue
                        if any(fnmatch.fnmatch(name.lower(), pat) for pat in IMPORT_SKIP_FILES):
                            skipped.append(rel + "  (looks like a secret)")
                            continue
                        size = full.stat().st_size
                        if size > MAX_IMPORT_FILE:
                            skipped.append(rel + f"  (too big: {size} bytes)")
                            continue
                        count += 1
                        total += size
                        if total > budget or count > MAX_IMPORT_FILES:
                            raise SandboxError(
                                f"{src} is too large for the sandbox: more than {budget // 1_000_000} MB or "
                                f"{MAX_IMPORT_FILES} files. Point --project at a smaller folder, "
                                "or raise sandbox.work_size.")
                        info = tarfile.TarInfo(rel)
                        info.size, info.mode, info.mtime = size, 0o644, int(full.stat().st_mtime)
                        if name.endswith((".sh", ".py")) or "." not in name:
                            info.mode = 0o755
                        with open(full, "rb") as fh:
                            tar.addfile(info, fh)
        except OSError as exc:
            raise SandboxError(f"could not read the project folder: {exc}") from exc
        if dest != "/work":
            self._docker(["exec", self.name, "mkdir", "-p", dest], 30.0)
        # The tar is streamed from the file, never loaded into RAM whole.
        code, out, _ = self._docker(["exec", "-i", self.name, "tar", "-x", "-C", dest], 300.0, baseline_tar)
        if code != 0:
            raise SandboxError("copying the project into the sandbox failed: "
                               + out[:400].decode("utf-8", "replace"))
        return {"files": count, "bytes": total, "skipped": skipped[:MAX_LISTED]}

    # ---- changes out --------------------------------------------------------------
    def export_tar(self, dest: Path, first: list[str], timeout_s: float = 300.0) -> dict[str, Any]:
        """Save the files of /work as a tar file on the host, within a budget.

        The archive is written by exporter.py inside the box (see that file for
        the order and the limits). Returns its report, plus `cut` if the stream
        had to be stopped. Raises SandboxError only when nothing came out.

        The time limit is kept by a second thread that ends the copy when the
        time is up. Looking at the clock between two reads is not enough: a box
        that goes silent would leave the harness waiting in a read for ever,
        with the GPU lock held. A copy that was cut keeps what arrived, and the
        change report is then marked incomplete; it is not thrown away.
        """
        budget = int(size_bytes(self.cfg.work_size) * 1.1)
        request = json.dumps({"first": first, "max_file": MAX_EXPORT_FILE, "max_total": budget,
                              "max_files": MAX_EXPORT_FILES}).encode()
        cap = budget + MAX_EXPORT_FILES * 2048 + 1_000_000      # contents + tar headers
        # NO_CTRL_C: this is the copy that saves the person's work at the end
        # of a session. A second Ctrl+C from someone who thinks the harness
        # hangs must not cut it off (review G, N3).
        proc = subprocess.Popen([self.docker, "exec", "-i", self.name, "python3", "-I", EXPORTER],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                creationflags=NO_CTRL_C)
        stdin, stdout, stderr = proc.stdin, proc.stdout, proc.stderr
        assert stdin is not None and stdout is not None and stderr is not None
        err = bytearray()

        def feed() -> None:
            try:
                stdin.write(request)
                stdin.close()
            except OSError:
                pass

        def drain() -> None:
            while chunk := stderr.read(65536):
                err.extend(chunk)
                del err[:-300_000]            # only the end matters: the report is the last line

        finished = threading.Event()
        timed_out = threading.Event()

        def end_at_the_deadline() -> None:
            if not finished.wait(timeout_s):
                timed_out.set()
                proc.kill()                   # the read below then sees the end of the stream

        helpers = [threading.Thread(target=feed, daemon=True), threading.Thread(target=drain, daemon=True),
                   threading.Thread(target=end_at_the_deadline, daemon=True)]
        for t in helpers:
            t.start()
        written, cut = 0, False
        try:
            with open(dest, "wb") as sink:
                # read1: whatever has arrived, not "wait until a full megabyte is there".
                while chunk := stdout.read1(1 << 20):
                    written += len(chunk)
                    if written > cap:
                        cut = True
                        break
                    sink.write(chunk)
            if cut:
                proc.kill()
            code = proc.wait(timeout=60)
        except BaseException:
            proc.kill()
            proc.wait()
            raise
        finally:
            finished.set()
        cut = cut or timed_out.is_set()
        for t in helpers:
            t.join(timeout=5)
        report: dict[str, Any] = {}
        for line in reversed(bytes(err).decode("utf-8", "replace").splitlines()):
            if line.startswith("PADDOCK-EXPORT "):
                try:
                    report = dict(json.loads(line[len("PADDOCK-EXPORT "):]))
                except (ValueError, TypeError):
                    report = {}
                break
        if not report and (written == 0 or (code != 0 and not cut)):
            # Nothing came out, or the exporter itself failed. (A copy that WE cut
            # short has no report either, but what arrived is kept and flagged.)
            dest.unlink(missing_ok=True)
            raise SandboxError("the workspace could not be copied out of the sandbox: "
                               + bytes(err[-300:]).decode("utf-8", "replace"))
        report["cut"] = cut
        report["no_report"] = "seen" not in report
        return report

    def export_changes(self, baseline_tar: Path | None, out_dir: Path) -> dict[str, Any]:
        """Write workspace.tar and changes.patch by comparing /work with what went in.

        First every process the model started is killed, so nothing can change
        the files (or answer in the exporter's place) while they are copied.
        The tar that comes out is READ, never unpacked: unpacking an untrusted
        archive is how files end up outside the folder you chose.
        """
        baseline = baseline_tar if baseline_tar is not None and baseline_tar.exists() else None
        first: list[str] = []
        if baseline is not None:
            with tarfile.open(baseline, "r") as tar:
                first = [m.name for m in tar if m.isreg()]
        self.reset()
        ws_tar = out_dir / "workspace.tar"
        report = self.export_tar(ws_tar, first)
        return write_patch(baseline, ws_tar, out_dir / "changes.patch", report)


def _is_link(path: Path) -> bool:
    """Symbolic links and Windows junctions: both can point outside the project."""
    return path.is_symlink() or bool(getattr(os.path, "isjunction", lambda p: False)(path))


def _clean(name: str) -> str | None:
    """A tar member name as a safe relative path for REPORTING, or None to ignore it."""
    parts = [p for p in name.replace("\\", "/").split("/") if p not in ("", ".")]
    if not parts or ".." in parts or EXPORT_SKIP_PARTS & set(parts):
        return None
    text = "/".join(parts)
    if text.endswith(".pyc") or visible(text) != text or "\t" in text or "\n" in text:
        return None           # control characters, invisible marks, names that are not valid text
    return text


def _tar_hashes(tar: tarfile.TarFile) -> tuple[dict[str, tuple[str, tarfile.TarInfo]], int, bool]:
    """({clean path: (sha256, member)}, names ignored, archive ended early).

    Regular files only. Contents are hashed in pieces and never kept, so the
    size of the archive does not become memory use on the host.
    """
    index: dict[str, tuple[str, tarfile.TarInfo]] = {}
    ignored, broken = 0, False
    try:
        for member in tar:
            if not member.isreg():
                continue               # links and devices are reported nowhere and followed never
            rel = _clean(member.name)
            if rel is None or len(index) >= MAX_EXPORT_FILES:
                ignored += 1
                continue
            fh = tar.extractfile(member)   # a reader over the archive; nothing is written to disk
            if fh is None:
                continue
            digest = hashlib.sha256()
            seen = 0
            while chunk := fh.read(1 << 16):
                digest.update(chunk)
                seen += len(chunk)
            if seen != member.size:
                broken = True          # the archive ends inside this file: do not report half a file
                break
            index[rel] = (digest.hexdigest(), member)
    except (tarfile.TarError, EOFError, OSError):
        broken = True                  # cut short: keep what was complete
    return index, ignored, broken


def _ends_properly(tar_path: Path) -> bool:
    """A complete tar file is made of 512-byte blocks and ends with at least two empty ones.

    Python's tar reader treats an archive that simply stops as a shorter
    archive and says nothing. This check is what notices.
    """
    size = tar_path.stat().st_size
    if size < 1024 or size % 512:
        return False
    with open(tar_path, "rb") as fh:
        fh.seek(size - 1024)
        return not any(fh.read(1024))


def split_lines(text: str) -> list[str]:
    """Split on newline ONLY. (str.splitlines also splits on form feed and other
    rare characters, which would give a diff that does not match the file.)"""
    parts = text.split("\n")
    lines = [p + "\n" for p in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def file_diff(path: str, old: bytes | None, new: bytes | None, existed: bool) -> list[str]:
    """Unified diff of one file as display-safe text, or a one-line note when it cannot be shown."""
    def note(why: str) -> list[str]:
        return [f"# {path}: {why}; see workspace.tar\n"]

    if old is None or new is None:
        return note(f"larger than {MAX_DIFF_FILE} bytes, not shown")
    if b"\0" in old[:8192] or b"\0" in new[:8192]:
        return note("binary file, not shown")
    a, b = split_lines(old.decode("utf-8", "replace")), split_lines(new.decode("utf-8", "replace"))
    if len(a) > MAX_DIFF_LINES or len(b) > MAX_DIFF_LINES:
        return note(f"more than {MAX_DIFF_LINES} lines, not shown")
    out: list[str] = []
    escaped = False
    for line in difflib.unified_diff(a, b, fromfile="a/" + path if existed else "/dev/null", tofile="b/" + path):
        shown = visible(line)
        escaped = escaped or shown != line
        out.append(shown if shown.endswith("\n") else shown + "\n\\ No newline at end of file\n")
    if escaped:
        out.insert(0, f"# {path}: contains control or invisible characters, written here as \\xNN. "
                      "This part of the patch is for reading and will not apply as it is.\n")
    return out


def write_patch(baseline_tar: Path | None, workspace_tar: Path, patch_path: Path,
                report: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compare two tar files member by member and write a text diff. Bounded in memory, size and time."""
    started = time.monotonic()
    report = report or {}
    notes: list[str] = []
    try:
        tarfile.open(workspace_tar, "r").close()
    except (tarfile.TarError, OSError, EOFError) as exc:
        # A copy that was cut very early, or one the box garbled on purpose, may
        # not be an archive at all. That must not cost the run its report.
        note = (f"the copy of the workspace could not be read as an archive ({type(exc).__name__}); "
                "nothing can be said about what changed")
        patch_path.write_text(f"# {note}\n", encoding="utf-8")
        return {"added": [], "modified": [], "deleted": [],
                "counts": {"added": 0, "modified": 0, "deleted": 0, "left_in_sandbox": int(report.get("left_out") or 0)},
                "left_in_sandbox": [], "complete": False, "notes": [note]}
    with tarfile.open(workspace_tar, "r") as after_tar:
        after, ignored, broken = _tar_hashes(after_tar)
        broken = broken or not _ends_properly(workspace_tar)
        before: dict[str, tuple[str, tarfile.TarInfo]] = {}
        before_tar = tarfile.open(baseline_tar, "r") if baseline_tar else None
        try:
            if before_tar is not None:
                before, _, _ = _tar_hashes(before_tar)
            left_out = {c for c in (_clean(str(n)) for n in report.get("left_out_names") or []) if c}
            added = sorted(set(after) - set(before))
            deleted = sorted(set(before) - set(after) - left_out)
            modified = sorted(p for p in set(after) & set(before) if after[p][0] != before[p][0])

            def content(tar: tarfile.TarFile | None, entry: tuple[str, tarfile.TarInfo] | None) -> bytes | None:
                if entry is None or tar is None:
                    return b""
                if entry[1].size > MAX_DIFF_FILE:
                    return None
                fh = tar.extractfile(entry[1])
                return fh.read(MAX_DIFF_FILE + 1) if fh is not None else b""

            size = 0
            with open(patch_path, "w", encoding="utf-8", errors="backslashreplace", newline="\n") as sink:
                changed = modified + added          # your own files first, new files after
                for i, path in enumerate(changed):
                    if size > MAX_PATCH_BYTES or time.monotonic() - started > DIFF_TIME_S:
                        notes.append(f"{len(changed) - i} changed file(s) are not shown in the patch: "
                                     "it reached its size or time limit")
                        sink.write(f"# {len(changed) - i} more changed file(s) are not shown (limit reached); "
                                   "see workspace.tar\n")
                        break
                    try:
                        lines = file_diff(path, content(before_tar, before.get(path)),
                                          content(after_tar, after[path]), path in before)
                    except Exception as exc:  # noqa: BLE001 - one odd file must not cost the whole report
                        lines = [f"# {path}: could not be compared ({type(exc).__name__}); see workspace.tar\n"]
                    for line in lines:
                        size += len(line)
                        sink.write(line)
                for path in deleted[:MAX_LISTED]:
                    sink.write(f"# deleted: {path}\n")
        finally:
            if before_tar is not None:
                before_tar.close()
    if ignored:
        notes.append(f"{ignored} file(s) with unusual names, or beyond the {MAX_EXPORT_FILES}-file limit, "
                     "were not compared")
    n_left = int(report.get("left_out") or 0)
    if n_left:
        notes.append(f"{n_left} file(s) ({int(report.get('left_out_bytes') or 0) // 1_000_000} MB by their own "
                     "claim) were left in the sandbox: too big, or the copy budget was spent")
    incomplete = bool(broken or report.get("cut") or report.get("no_report") or report.get("walk_cut"))
    if incomplete:
        notes.append("the copy of the workspace was cut short: files listed as deleted may only be missing "
                     "from the copy")
    return {"added": added[:MAX_LISTED], "modified": modified[:MAX_LISTED], "deleted": deleted[:MAX_LISTED],
            "counts": {"added": len(added), "modified": len(modified), "deleted": len(deleted),
                       "left_in_sandbox": n_left},
            "left_in_sandbox": [visible(str(n)) for n in (report.get("left_out_names") or [])[:50]],
            "complete": not incomplete and not n_left, "notes": notes}


DOCKER_CLI_S = 60.0       # a Docker that does not answer in this time is treated as broken


def _docker_cli(args: list[str], timeout_s: float = DOCKER_CLI_S) -> subprocess.CompletedProcess[str]:
    """One short docker command. A Docker that hangs must not hang the harness (it may hold the GPU lock)."""
    try:
        # Not the Windows code page: a build log can hold bytes that it has no letter for.
        return subprocess.run(args, capture_output=True, encoding="utf-8", errors="replace", timeout=timeout_s,
                              creationflags=NO_CTRL_C)
    except subprocess.TimeoutExpired as exc:
        raise SandboxError(f"docker did not answer within {timeout_s:.0f} s ({' '.join(args[1:3])})") from exc
    except OSError as exc:
        raise SandboxError(f"docker could not be started: {exc}") from exc


def build_image(cfg: SandboxConfig, context: Path, docker: str = "docker") -> None:
    result = _docker_cli([docker, "build", "-t", cfg.image, str(context)], 1800.0)
    if result.returncode != 0:
        raise SandboxError("image build failed:\n" + result.stderr[-2000:])


def image_exists(cfg: SandboxConfig, docker: str = "docker") -> bool:
    return _docker_cli([docker, "image", "inspect", cfg.image]).returncode == 0


def leftover_containers(docker: str = "docker", label: str = RUN_LABEL) -> list[str]:
    """Names of boxes still around from a run that was killed. SandboxError if Docker cannot say."""
    result = _docker_cli([docker, "ps", "-a", "--filter", "label=" + label, "--format", "{{.Names}}"])
    if result.returncode != 0:
        raise SandboxError("docker could not list containers: " + result.stderr.strip()[-300:])
    return [n for n in result.stdout.split() if n]


def remove_leftovers(docker: str = "docker") -> list[str]:
    """Remove RUN boxes left behind by a run that was killed. Returns their names."""
    names = leftover_containers(docker)
    for name in names:
        result = _docker_cli([docker, "rm", "-f", name])
        if result.returncode != 0:
            raise SandboxError(f"a sandbox left by an earlier run could not be removed ({name}): "
                               + result.stderr.strip()[-200:])
    return names
