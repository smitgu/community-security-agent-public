"""Windows process ownership for the launcher; standard library only."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import webbrowser
from pathlib import Path


def open_app_window(url: str) -> bool:
    try:
        return webbrowser.open(url)
    except Exception:  # noqa: BLE001
        return False


class WinJob:
    """A Windows job object for one child: every process the child starts belongs to it too, even one whose
    parent has already exited, and all of them end when the job is terminated or this script exits. Only a process
    started with CREATE_BREAKAWAY_FROM_JOB leaves it: the update worker, which stops the app and starts it again."""

    def __init__(self) -> None:
        import ctypes
        from ctypes import wintypes

        class IoCounters(ctypes.Structure):
            _fields_ = [(n, ctypes.c_uint64) for n in ("r_ops", "w_ops", "o_ops", "r_bytes", "w_bytes", "o_bytes")]

        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IoCounters),
                        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
        k.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
        k.OpenProcess.restype = wintypes.HANDLE
        k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
        k.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        k.TerminateJobObject.argtypes = (wintypes.HANDLE, wintypes.UINT)
        k.CloseHandle.argtypes = (wintypes.HANDLE,)
        self._k = k
        self.handle = k.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = Extended()
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x800  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE, _BREAKAWAY_OK
        if not k.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):  # extended limits
            error = ctypes.WinError(ctypes.get_last_error())
            k.CloseHandle(self.handle)
            raise error

    def add(self, pid: int) -> bool:
        h = self._k.OpenProcess(0x0100 | 0x0001, False, pid)  # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if not h:
            return False
        try:
            return bool(self._k.AssignProcessToJobObject(self.handle, h))
        finally:
            self._k.CloseHandle(h)

    def terminate(self) -> None:
        if self.handle:
            self._k.TerminateJobObject(self.handle, 1)
            self._k.CloseHandle(self.handle)
            self.handle = None


# The pipe gates the real command: it cannot start descendants until its wrapper is in the job.
_WINDOWS_CHILD = ("import json, os, subprocess, sys\n"
                  "print(os.getpid(), flush=True)\n"
                  "cmd = json.load(sys.stdin)\n"
                  "sys.stdin.close()\n"
                  "sys.exit(subprocess.call(cmd, stdin=subprocess.DEVNULL))\n")


def spawn(cmd: list[str], *, cwd: Path, env: dict, job_type=WinJob) -> tuple[subprocess.Popen, WinJob]:
    kw: dict = {"cwd": str(cwd), "env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE,
                "stderr": subprocess.STDOUT}
    # a console of its own, with no window: Ctrl+C reaches start.py alone, and what the child runs (npm, cmd.exe for
    # a .cmd) cannot set this window's title
    kw["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    kw["stdin"] = subprocess.PIPE
    job = job_type()
    proc = None
    try:
        # Windows venv redirectors create a separate job that closes when the wrapper exits. Use the base
        # interpreter for this stdlib-only gate so orphaned descendants stay in our job until we stop it.
        python = getattr(sys, "_base_executable", sys.executable)
        proc = subprocess.Popen([python, "-I", "-S", "-c", _WINDOWS_CHILD], **kw)
        wrapper_pid = int(proc.stdout.readline())
        if not job.add(wrapper_pid):
            raise OSError("Windows could not assign the child to a job; no service was started")
        proc.stdin.write(json.dumps(cmd).encode("utf-8"))
        proc.stdin.close()  # EOF releases the command, with all descendants now covered by the job.
    except BaseException:
        job.terminate()
        if proc is not None:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            proc.stdin.close()
            proc.stdout.close()
        raise
    return proc, job
