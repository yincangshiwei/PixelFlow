"""计算可用于调度的物理内存，探测失败时采用保守值。"""
import os


def available_bytes(*, fallback: int | None = 2 * 1024**3) -> int | None:
    try:
        if os.name == "nt":
            import ctypes
            status = (ctypes.c_ulonglong * 8)()
            status[0] = ctypes.sizeof(status)
            if (ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
                    and status[1] > 0 and status[2] <= status[1]):
                return status[2]
        else:
            pages, size = os.sysconf("SC_AVPHYS_PAGES"), os.sysconf("SC_PAGE_SIZE")
            if pages >= 0 and size > 0:
                return pages * size
    except (AttributeError, OSError, ValueError):
        pass
    return fallback
