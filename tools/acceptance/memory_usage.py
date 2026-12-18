"""只读取本次测量进程的峰值工作集，单位 MiB。"""
import os
import sys


def peak_mib(pid=None):
    if os.name=="nt":
        import ctypes as c
        from ctypes import wintypes as w

        class Stats(c.Structure):
            _fields_ = [("cb",w.DWORD),("faults",w.DWORD),("peak",c.c_size_t),("current",c.c_size_t),
                        ("pagedPeak",c.c_size_t),("paged",c.c_size_t),("nonPagedPeak",c.c_size_t),
                        ("nonPaged",c.c_size_t),("pageFile",c.c_size_t),("peakFile",c.c_size_t)]
        kernel = c.WinDLL("kernel32",use_last_error=True)
        api = c.WinDLL("psapi",use_last_error=True)
        kernel.OpenProcess.restype = w.HANDLE
        kernel.OpenProcess.argtypes = [w.DWORD,w.BOOL,w.DWORD]
        kernel.CloseHandle.argtypes = [w.HANDLE]
        api.GetProcessMemoryInfo.argtypes = [w.HANDLE,c.POINTER(Stats),w.DWORD]
        handle = kernel.OpenProcess(0x0400|0x0010,False,pid or os.getpid())
        if not handle:
            raise c.WinError(c.get_last_error())
        try:
            info = Stats()
            info.cb = c.sizeof(info)
            if not api.GetProcessMemoryInfo(handle,c.byref(info),info.cb):
                raise c.WinError(c.get_last_error())
            return round(info.peak/1048576,1)
        finally:
            kernel.CloseHandle(handle)
    if pid and pid!=os.getpid():
        if sys.platform=="linux":
            from pathlib import Path
            for line in Path(f"/proc/{pid}/status").read_text().splitlines():
                if line.startswith("VmHWM:"):
                    return round(int(line.split()[1])/1024,1)
        return None
    import resource
    scale = 1024 if sys.platform!="darwin" else 1048576
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/scale,1)
