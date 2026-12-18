"""Windows 引擎异常退出时，同时停止安装器和它启动的依赖下载进程。"""
import os
import signal
from contextlib import contextmanager


@contextmanager
def managed_tree(child):
    if os.name != "nt":
        def stop_group():
            try:
                os.killpg(child.pid,signal.SIGTERM)
            except ProcessLookupError:
                pass
        yield stop_group
        return
    import ctypes as c
    from ctypes import wintypes as w

    class BasicLimits(c.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit",c.c_int64), ("PerJobUserTimeLimit",c.c_int64),
            ("LimitFlags",w.DWORD), ("MinimumWorkingSetSize",c.c_size_t),
            ("MaximumWorkingSetSize",c.c_size_t), ("ActiveProcessLimit",w.DWORD),
            ("Affinity",c.c_size_t), ("PriorityClass",w.DWORD), ("SchedulingClass",w.DWORD),
        ]

    class ExtendedLimits(c.Structure):
        _fields_ = [
            ("BasicLimitInformation",BasicLimits), ("IoInfo",c.c_uint64 * 6),
            ("ProcessMemoryLimit",c.c_size_t), ("JobMemoryLimit",c.c_size_t),
            ("PeakProcessMemoryUsed",c.c_size_t), ("PeakJobMemoryUsed",c.c_size_t),
        ]

    kernel = c.WinDLL("kernel32",use_last_error=True)
    create = kernel.CreateJobObjectW
    create.argtypes = [w.LPVOID,w.LPCWSTR]
    create.restype = w.HANDLE
    configure = kernel.SetInformationJobObject
    configure.argtypes = [w.HANDLE,c.c_int,w.LPVOID,w.DWORD]
    assign = kernel.AssignProcessToJobObject
    assign.argtypes = [w.HANDLE,w.HANDLE]
    terminate = kernel.TerminateJobObject
    terminate.argtypes = [w.HANDLE,w.UINT]
    close = kernel.CloseHandle
    close.argtypes = [w.HANDLE]

    handle = create(None,None)
    if not handle:
        raise c.WinError(c.get_last_error())
    try:
        limits = ExtendedLimits()
        limits.BasicLimitInformation.LimitFlags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not configure(handle,9,c.byref(limits),c.sizeof(limits)) or not assign(handle,int(child._handle)):
            raise c.WinError(c.get_last_error())
        def stop_group():
            if not terminate(handle,1) and child.poll() is None:
                raise c.WinError(c.get_last_error())
        yield stop_group
    finally:
        close(handle)
