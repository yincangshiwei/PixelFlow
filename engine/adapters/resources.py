"""本机调度预算。系统探测只读，不依赖模型环境或额外安装包。"""
from __future__ import annotations

import ctypes
import math
import os
import threading
import time

from .memory import available_bytes


def usable_cores():
    count = os.cpu_count() or 1
    try:
        if hasattr(os, "sched_getaffinity"):
            count = min(count, len(os.sched_getaffinity(0)))
        elif os.name == "nt":
            proc, system = ctypes.c_size_t(), ctypes.c_size_t()
            if ctypes.windll.kernel32.GetProcessAffinityMask(
                    ctypes.c_void_p(-1), ctypes.byref(proc), ctypes.byref(system)):
                count = min(count, proc.value.bit_count())
    except (OSError, AttributeError, ValueError):
        pass
    return max(1, count)


def _times():
    """累计空闲、总 CPU 时间（秒）。采样间隔由任务自然推进，不阻塞界面。"""
    try:
        if os.name == "nt":
            idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
            if ctypes.windll.kernel32.GetSystemTimes(
                    ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                return idle.value / 1e7, (kernel.value + user.value) / 1e7
        elif os.path.isfile("/proc/stat"):
            with open("/proc/stat", encoding="ascii") as stream:
                ticks = list(map(int, stream.readline().split()[1:9]))
            hz = os.sysconf("SC_CLK_TCK")
            return sum(ticks[3:5])/hz, sum(ticks)/hz
    except (OSError, AttributeError, ValueError, IndexError):
        pass
    return None


_lock = threading.Lock()
_previous = None
_headroom = 1.0


def _idle_fraction():
    global _previous, _headroom
    with _lock:
        now = time.monotonic()
        if _previous and now - _previous[0] < .35:
            return _headroom
        ticks = _times()
        if ticks is None:
            return .75
        idle, total = ticks
        own = time.process_time()
        if _previous:
            _, old_idle, old_total, old_own = _previous
            # 保留当前进程已在使用的算力，避免因自己的编码工作反复收缩并发。
            if total > old_total:
                _headroom = min(1., max(0., (idle-old_idle + own-old_own)/(total-old_total)))
        _previous = now, idle, total, own
        return _headroom


# 启动时记录一次计数，首次派发即可参考启动到本轮之间的 CPU 负载。
_idle_fraction()


def cpu_limit(level="standard"):
    if level == "off":
        return 1
    cores = usable_cores()
    # 可用核心数是上限，系统已有负载时再收紧。至少让小型双核设备能并行两项。
    ratio = .75 if level == "high" else .5
    cap = max(2, math.ceil(cores * ratio))
    return max(1, min(32, cap, math.ceil(cores*_idle_fraction())))


def memory_budget(free=None, level="standard"):
    """可同时在途的内存预算。低内存时仍允许一项独占运行。"""
    free = available_bytes() if free is None else free
    ratio = 65 if level == "high" else 50
    return max(1, min(free*ratio//100, free - 512*1024**2))
