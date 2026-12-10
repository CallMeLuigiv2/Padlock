"""Shared by every test: no test may ask the real GPU, and no watchdog thread may outlive its test."""
from __future__ import annotations

import threading
from typing import Iterator

import pytest

from paddock.watchdog import Watchdog

FAKE_GPU = {"vram_used_mb": 900.0, "vram_total_mb": 12282.0, "gpu_temp_c": 45.0, "gpu_util": 0.0}


@pytest.fixture(autouse=True)
def no_real_gpu_and_no_stray_watchdogs(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    # The watchdog reads the GPU by starting nvidia-smi from a thread of its own.
    monkeypatch.setattr("paddock.watchdog.gpu_sample", lambda: dict(FAKE_GPU))
    # The eval campaign waits between attempts until the PC has room for the model
    # again. A test must not depend on how much memory the PC running it has free.
    monkeypatch.setattr("paddock.evals.wait_for_memory", lambda guard, path, limit_s=45.0: "")
    yield
    # Since review C a watchdog keeps watching after its first alarm, until it is
    # stopped. A test that forgets to stop one must not leave it running into the next test.
    for thread in threading.enumerate():
        if isinstance(thread, Watchdog):
            thread.stop()
