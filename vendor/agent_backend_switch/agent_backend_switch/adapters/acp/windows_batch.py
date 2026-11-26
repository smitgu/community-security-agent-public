"""Run a Windows batch wrapper with its child processes in one Windows job."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys


# A batch file may forward its fixed argument list through another cmd parser.
# Reject shell syntax instead of trying to escape multiple parses.
_BATCH_SYNTAX = frozenset('"%!&|<>^()')


def _check_arguments(path: str, args: tuple[str, ...]) -> None:
    if any(char in '"%!' or ord(char) < 32 for char in path):
        raise ValueError("the command path cannot be passed safely to a Windows batch file")
    if any(char in _BATCH_SYNTAX or ord(char) < 32 for arg in args for char in arg):
        raise ValueError("the configured arguments cannot be passed safely to a Windows batch file")


def launch_arguments(path: str, args: tuple[str, ...]) -> tuple[str, ...]:
    _check_arguments(path, args)
    # A venv redirector could spawn another interpreter before the job is set.
    return sys._base_executable, "-I", "-S", str(Path(__file__).resolve()), path, *args


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimits), ("IoInfo", ctypes.c_uint64 * 6),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _join_child_job(kernel) -> None:
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = _ExtendedLimits()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not (kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            and kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
        error = ctypes.WinError(ctypes.get_last_error())
        kernel.CloseHandle(job)
        raise error
    # The helper holds the only handle. Its exit closes the job even if the
    # adapter terminates it before the batch command returns.


def _system_cmd(kernel) -> str:
    kernel.GetSystemDirectoryW.argtypes = (wintypes.LPWSTR, wintypes.UINT)
    kernel.GetSystemDirectoryW.restype = wintypes.UINT
    buf = ctypes.create_unicode_buffer(32768)
    size = kernel.GetSystemDirectoryW(buf, len(buf))
    if not 0 < size < len(buf):
        raise ctypes.WinError(ctypes.get_last_error())
    return str(Path(buf.value) / "cmd.exe")


def main(path: str, *args: str) -> int:
    _check_arguments(path, args)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    cmd = _system_cmd(kernel)
    _join_child_job(kernel)
    # /s removes the outer pair of quotes. The inner quotes keep the absolute
    # script name together. The interpreter cannot use its registry AutoRun.
    prefix = subprocess.list2cmdline((cmd, "/d", "/v:off", "/s", "/c"))
    payload = " ".join((f'"{path}"', subprocess.list2cmdline(args))).rstrip()
    return subprocess.call(f'{prefix} "{payload}"', executable=cmd, stdin=sys.stdin,
                           stdout=sys.stdout, stderr=sys.stderr,
                           creationflags=subprocess.CREATE_NO_WINDOW)


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
