"""A model server that belongs to the harness.

Runs and benchmarks do not use the Ollama that sits in your system tray. They
start their own `ollama serve` on another port, use it, and stop it. Reasons:

  * The GPU is given back for certain. The server is tied to the harness with a
    Windows Job Object (winjob.py). If the harness dies for any reason, Windows
    kills the server and the model leaves the GPU within about a second. With
    the tray Ollama the model would sit on the GPU until its keep-alive timer
    ran out, while the GPU lock already said "free".
  * Settings that can only be given when a server starts (how much GPU memory
    to leave unused, the cache precision) become usable, without restarting or
    reconfiguring your own Ollama.
  * Every run keeps its own server log, which records exactly how the model
    was split between the GPU and the CPU that time.
  * Nothing you do in your own Ollama can change a measurement, and no run can
    unload a model you are using.

Both servers read the same model folder. OLLAMA_NOPRUNE=1 makes sure the second
server never "tidies" files in it.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

from .backend import BackendError, OllamaBackend
from .config import ModelConfig
from .winjob import end_job, tie_to_parent

PRIVATE_PORT = 11435


class PrivateServer:
    def __init__(self, env: dict[str, str], log_path: Path, port: int = PRIVATE_PORT):
        self.env, self.log_path, self.port = env, log_path, port
        self.host = f"http://127.0.0.1:{port}"
        self._proc: subprocess.Popen[bytes] | None = None
        self._log: Any = None
        self._job: object | None = None

    def start(self) -> None:
        if shutil.which("ollama") is None:
            raise BackendError("the `ollama` program is not on PATH")
        probe = OllamaBackend(ModelConfig(host=self.host))
        try:
            probe.version()
        except BackendError:
            pass
        else:
            # Something already answers on our port: a server left by a killed
            # run, or another harness. It is not ours to use or to stop.
            raise BackendError(f"port {self.port} is already in use by another server")
        env = {**os.environ, **self.env,
               "OLLAMA_HOST": f"127.0.0.1:{self.port}",   # this PC only, never the network
               "OLLAMA_NOPRUNE": "1",        # never let a second server tidy the shared model folder
               "OLLAMA_NO_CLOUD": "1",       # no remote inference, no web search
               "OLLAMA_DEBUG": "1"}          # the log then shows the GPU/CPU split in detail
        self._log = open(self.log_path, "ab")
        # ON PURPOSE without the flags the other helper programs get (winjob.py,
        # NO_CTRL_C): the server stays within reach of the console's Ctrl+C. It
        # then leaves the GPU at once, by itself. With the flag, a Ctrl+C while
        # the harness waits for the model's first word would seem dead: a
        # blocked socket read is not woken by Ctrl+C on Windows (review G).
        self._proc = subprocess.Popen(["ollama", "serve"], env=env, stdout=self._log, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, creationflags=0)
        # If this harness is killed from outside, Windows kills the server too
        # (and the model runner it started), so the GPU is never left occupied.
        try:
            self._job = tie_to_parent(self._proc)
        except OSError as exc:
            self.stop()
            raise BackendError(f"could not tie the private server to the harness: {exc}") from exc
        for _ in range(60):
            if self._proc.poll() is not None:
                self.stop()
                raise BackendError(f"private server exited at once, see {self.log_path}")
            try:
                probe.version()
                return
            except BackendError:
                time.sleep(0.5)
        self.stop()
        raise BackendError("private server did not come up in 30 s")

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def stop(self) -> None:
        proc, self._proc = self._proc, None
        job, self._job = self._job, None
        if proc is not None:
            if job is not None:
                end_job(job)          # the server AND the model runner it started
            else:
                proc.terminate()
            try:
                proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                proc.kill()
        if self._log is not None:
            self._log.close()
            self._log = None
