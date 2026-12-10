"""Make a child process die with the harness, even if the harness is killed hard.

`finally:` blocks run on errors and on Ctrl+C. They do NOT run when the process
is ended from outside (Task Manager, a timeout that kills it, a power-user
`taskkill /F`). A model server we started would then live on, holding the GPU,
with nobody left to stop it.

Windows has a tool for exactly this: a Job Object with the "kill on close"
flag. The harness holds the only handle to the job. When the harness process
ends for ANY reason, Windows closes its handles, the job closes, and Windows
kills every process in the job (the child and anything the child started).
"""
from __future__ import annotations

import ctypes
import subprocess
import sys
from typing import Any

JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

# Ctrl+C in a console goes to EVERY program attached to that console, not
# only to the harness. So the helper programs the harness starts would die
# at the first Ctrl+C, before the harness has done its tear-down with them:
# the GPU lock helper (the lock was free while the model was still on the
# GPU; measured on 2026-12-10, lab notebook E14), the `docker exec` that
# saves the changes, the `nvidia-smi` that looks whether the GPU is empty.
#
# A child started in a new process group does not get Ctrl+C. The harness
# still does, and ends each of these itself. `OWN_CONSOLE` also gives the
# child a console of its own, without a window, which keeps Ctrl+Break and
# the closing of the window away from it too; it is used for the two
# helpers that live as long as the run (the lock helper, the box reaper)
# and not for the short ones, where a new console per call would cost time.
#
# The private model server gets NEITHER flag, on purpose (server.py says why).
NO_CTRL_C: int = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
OWN_CONSOLE: int = NO_CTRL_C | getattr(subprocess, "CREATE_NO_WINDOW", 0)


def tie_to_parent(proc: subprocess.Popen[Any]) -> object | None:
    """Put `proc` in a kill-on-close job. Keep the returned handle alive as long as the child should live."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", BasicLimits), ("IoInfo", IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = wintypes.HANDLE
    k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.SetInformationJobObject.restype = wintypes.BOOL
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.AssignProcessToJobObject.restype = wintypes.BOOL

    job = k32.CreateJobObjectW(None, None)
    if not job:
        raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
    info = ExtendedLimits()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k32.SetInformationJobObject(job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                                       ctypes.byref(info), ctypes.sizeof(info)):
        raise OSError(ctypes.get_last_error(), "SetInformationJobObject failed")
    if not k32.AssignProcessToJobObject(job, int(proc._handle)):  # type: ignore[attr-defined]
        error = ctypes.get_last_error()
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        k32.CloseHandle(job)
        raise OSError(error, "AssignProcessToJobObject failed")
    return job


def end_job(job: object | None) -> None:
    """Kill every process in the job now (the child AND whatever it started), then let go of the job.

    Stopping only the child would leave its own children running: `ollama
    serve` starts a separate model-runner process, and that one holds the GPU.
    """
    if job is None or sys.platform != "win32":
        return
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.TerminateJobObject.restype = wintypes.BOOL
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.TerminateJobObject(job, 1)
    k32.CloseHandle(job)
