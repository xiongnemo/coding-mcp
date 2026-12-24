"""Windows worker: join a kill-on-close Job Object before launching any child."""
import ctypes as C
from ctypes import wintypes as W
import subprocess
import sys


class Basic(C.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", C.c_longlong), ("PerJobUserTimeLimit", C.c_longlong),
        ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", C.c_size_t),
        ("MaximumWorkingSetSize", C.c_size_t), ("ActiveProcessLimit", W.DWORD),
        ("Affinity", C.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD),
    ]


class IO(C.Structure):
    _fields_ = [(name, C.c_ulonglong) for name in (
        "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
        "ReadTransferCount", "WriteTransferCount", "OtherTransferCount",
    )]


class Extended(C.Structure):
    _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO),
                ("ProcessMemoryLimit", C.c_size_t), ("JobMemoryLimit", C.c_size_t),
                ("PeakProcessMemoryUsed", C.c_size_t), ("PeakJobMemoryUsed", C.c_size_t)]


def main():
    kernel32 = C.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.argtypes = [C.c_void_p, W.LPCWSTR]
    kernel32.CreateJobObjectW.restype = W.HANDLE
    kernel32.SetInformationJobObject.argtypes = [W.HANDLE, C.c_int, C.c_void_p, W.DWORD]
    kernel32.SetInformationJobObject.restype = W.BOOL
    kernel32.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    kernel32.AssignProcessToJobObject.restype = W.BOOL
    kernel32.GetCurrentProcess.restype = W.HANDLE
    job = kernel32.CreateJobObjectW(None, None)
    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    if not job or not kernel32.SetInformationJobObject(job, 9, C.byref(limits), C.sizeof(limits)):
        raise C.WinError(C.get_last_error())
    if not kernel32.AssignProcessToJobObject(job, kernel32.GetCurrentProcess()):
        raise C.WinError(C.get_last_error())
    # The handle is not inherited. Leaving it open until worker exit also
    # kills background descendants when the primary command finishes.
    if len(sys.argv) == 4 and sys.argv[1] == "--cmd":
        # cmd.exe /S strips the outermost pair of quotes around the complete
        # command. Pass a raw command line rather than list2cmdline(), which
        # applies C-runtime backslash quoting incompatible with cmd grammar.
        exe, command = sys.argv[2:]
        line = f'"{exe}" /D /S /C "{command}"'
        return subprocess.run(line, executable=exe, check=False).returncode
    return subprocess.run(sys.argv[1:], check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
