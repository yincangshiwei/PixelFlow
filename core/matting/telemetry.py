"""抠图故障诊断。只读本机计数器，不启动命令、不导入模型、不等待采样。"""
from __future__ import annotations

import ctypes
import os
import re
import struct
import sys
import time
from functools import cache
from typing import NamedTuple

from .hardware import _get_cpu_name


def _read(probe, *args, default=None):
    # 单个计数器或驱动不可用时继续采集其他字段，不记录可能包含路径的异常。
    try:
        return probe(*args)
    except Exception:
        return default


def _mib(size):
    return round(size / 2**20, 2) if size is not None else None


def _label(value):
    if isinstance(value, bytes):
        value = value.decode("utf-16-le", errors="replace")
    if not isinstance(value, str):
        return None
    text = " ".join(value.partition("\0")[0].split())
    if text and len(text) <= 160 and not re.search(r"[\\/#]|[a-zA-Z]:|(?:VEN|DEV|SUBSYS)_\w+", text):
        return text


def _adapter(query):
    name = _label(query("DriverDesc")) or _label(query("HardwareInformation.AdapterString"))
    if not name:
        return None
    driver = _label(query("DriverVersion"))
    if driver and not re.fullmatch(r"\d+(?:\.\d+){1,5}", driver):
        driver = None
    # DWORD 在显存大于 4 GiB 时可能饱和或截断，优先使用驱动给出的 64 位容量。
    size = None
    for key in ("HardwareInformation.qwMemorySize", "HardwareInformation.MemorySize"):
        value = query(key)
        if isinstance(value, bytes) and len(value) in (4, 8):
            value = int.from_bytes(value, "little")
        if isinstance(value, int) and 0 < value < 2**50 and value != 0xffffffff:
            size = value
            break
    return {"name": name, "driver_version": driver, "vram_mib": _mib(size)}


def _windows_gpus():
    """按 Windows 当前视频映射枚举，合并同一适配器的多个显示输出。"""
    import winreg

    prefix = "\\registry\\machine\\"
    adapters = {}
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\VIDEO") as video:
        for i in range(winreg.QueryInfoKey(video)[1]):
            # 枚举期间也可能发生显示设备插拔。
            entry = _read(winreg.EnumValue, video, i)
            if not entry:
                continue
            name, path, _ = entry
            if not re.fullmatch(r"\\Device\\Video\d+", name, re.I) or not isinstance(path, str):
                continue
            path = path.lower()
            if not path.startswith(prefix + "system\\currentcontrolset\\control\\video\\"):
                continue
            group = path.rpartition("\\")[0]
            if group in adapters:
                continue
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path[len(prefix):]) as key:
                    def query(field):
                        return _read(winreg.QueryValueEx, key, field, default=(None,))[0]

                    if info := _adapter(query):
                        adapters[group] = info
            except OSError:
                continue
    return list(adapters.values())


@cache
def _kernel():
    kernel = ctypes.WinDLL("kernel32", winmode=0x800, use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    return kernel


def _proc_sizes(path, fields):
    sizes = {}
    with open(path, "rb") as stream:
        for line in stream:
            key, _, value = line.partition(b":")
            if key in fields:
                sizes[key] = int(value.split()[0]) * 1024
    return sizes


def _memory():
    if os.name == "nt":
        # MEMORYSTATUSEX 前两个 DWORD 分别为结构长度和负载百分比。
        data = (ctypes.c_uint64 * 8)()
        data[0] = ctypes.sizeof(data)
        if not _kernel().GlobalMemoryStatusEx(ctypes.byref(data)):
            return None
        total, available = data[1], data[2]
    else:
        sizes = _proc_sizes("/proc/meminfo", (b"MemTotal", b"MemAvailable"))
        total, available = sizes[b"MemTotal"], sizes[b"MemAvailable"]
    if total > 0 and 0 <= available <= total:
        return total, available


def _system_times():
    if os.name == "nt":
        idle, kernel, user = ctypes.c_uint64(), ctypes.c_uint64(), ctypes.c_uint64()
        if _kernel().GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            # GetSystemTimes 的 kernel 已经包含 idle。
            return idle.value, kernel.value + user.value
    else:
        with open("/proc/stat", "rb") as stream:
            ticks = list(map(int, stream.readline().split()[1:9]))
        return sum(ticks[3:5]), sum(ticks)


def _cpu_name():
    if os.name == "nt":
        name = _label(_get_cpu_name())
        return None if name == "未知" else name
    with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as stream:
        for line in stream:
            if line.startswith("model name"):
                return _label(line.partition(":")[2])


def _core_counts(data):
    # SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX 的每条 RelationProcessorCore 对应一个核心。
    # PROCESSOR_RELATIONSHIP 的两个标记和 20 字节保留区后是 GroupCount 与 GROUP_AFFINITY。
    header = struct.Struct("<II22xH")
    affinity = struct.Struct("<QH6x" if ctypes.sizeof(ctypes.c_size_t) == 8 else "<IH6x")
    offset = physical = logical = 0
    while offset < len(data):
        relation, size, groups = header.unpack_from(data, offset)
        if (relation != 0 or not groups or size < header.size + groups * affinity.size
                or offset + size > len(data)):
            raise ValueError("处理器拓扑记录无效")
        for i in range(groups):
            mask, _ = affinity.unpack_from(data, offset + header.size + i * affinity.size)
            if not mask:
                raise ValueError("处理器核心缺少逻辑线程")
            logical += mask.bit_count()
        physical += 1
        offset += size
    return physical or None, logical or None


def _windows_cores():
    query = _kernel().GetLogicalProcessorInformationEx
    length = ctypes.c_uint32()
    # RelationProcessorCore = 0。热插拔时系统可能在两次查询间增加所需空间。
    buffer = None
    for _ in range(3):
        if query(0, buffer, ctypes.byref(length)):
            return _core_counts(buffer.raw[:length.value])
        if ctypes.get_last_error() != 122 or not length.value:  # ERROR_INSUFFICIENT_BUFFER
            break
        buffer = ctypes.create_string_buffer(length.value)
    return None, None


def hardware_info() -> dict:
    """静态硬件摘要。显存为驱动报告的容量，不含系统共享内存的动态占用。"""
    if os.name == "nt":
        system = "Windows"
        version = _read(lambda: ".".join(map(str, sys.getwindowsversion().platform_version)))
        physical, logical = _read(_windows_cores, default=(None, None))
    else:
        system, version = sys.platform, _read(lambda: os.uname().release)
        physical, logical = None, None
    memory = _read(_memory)
    return {
        "os_name": system, "os_version": version,
        "cpu_name": _read(_cpu_name), "cpu_physical_cores": physical,
        "cpu_logical_cores": logical or _read(os.cpu_count),
        "memory_total_mib": _mib(memory[0]) if memory else None,
        "gpus": _read(_windows_gpus, default=[]) if os.name == "nt" else [],
    }


class _Process(NamedTuple):
    created: int
    cpu_s: float
    working_set: int | None = None
    peak_working_set: int | None = None
    private: int | None = None
    faults: int | None = None


class _ProcessMemory(ctypes.Structure):
    """PROCESS_MEMORY_COUNTERS_EX，跳过四项池配额和两项页文件计数。"""
    _fields_ = [
        ("size", ctypes.c_uint32), ("faults", ctypes.c_uint32),
        ("peak", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
        ("unused", ctypes.c_size_t * 6), ("private", ctypes.c_size_t),
    ]


def _windows_process(pid):
    lib = _kernel()
    handle = ctypes.c_void_p(lib.OpenProcess(0x1000, False, pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        created, exited, kernel, user = (ctypes.c_uint64() for _ in range(4))
        if not lib.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited),
                                   ctypes.byref(kernel), ctypes.byref(user)) or exited.value:
            return None
        cpu_s = (kernel.value + user.value) / 1e7
        data = _ProcessMemory()
        data.size = ctypes.sizeof(data)
        if _read(lambda: lib.K32GetProcessMemoryInfo(handle, ctypes.byref(data), data.size)):
            return _Process(created.value, cpu_s, data.working_set, data.peak, data.private, data.faults)
        return _Process(created.value, cpu_s)
    finally:
        lib.CloseHandle(handle)


def _process(pid):
    if type(pid) is not int or not 0 < pid < 2**32:
        return None
    if os.name == "nt":
        return _windows_process(pid)
    with open(f"/proc/{pid}/stat", "rb") as stream:
        # 第二列进程名可带空格或括号，只解析最后一个右括号之后的数字字段。
        fields = stream.read().rpartition(b") ")[2].split()
    stats = _read(_proc_sizes, f"/proc/{pid}/status", (b"VmRSS", b"VmHWM"), default={})
    cpu_s = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
    return _Process(int(fields[19]), cpu_s, stats.get(b"VmRSS"), stats.get(b"VmHWM"),
                    faults=int(fields[7]) + int(fields[9]))


class ProcessSampler:
    """同一模型进程的连续快照。CPU 百分比以整机为 100%，核心数是区间等效值。"""
    def __init__(self, pid: int):
        self._pid = pid
        self._cores = _read(os.cpu_count)
        self._last = self._system = self._process = self._created = None

    def sample(self) -> dict:
        now = time.monotonic()
        interval = now - self._last if self._last is not None and now > self._last else None
        memory = _read(_memory)
        system = _read(_system_times)
        proc = _read(_process, self._pid)
        if proc:
            if self._created is None:
                self._created = proc.created
            elif self._created != proc.created:
                proc = None  # 原进程退出后，系统可能重用 PID。
        system_pct = cores = proc_pct = None
        if self._system and system:
            idle, total = (n - p for n, p in zip(system, self._system))
            if total > 0 and 0 <= idle <= total:
                system_pct = round(100 * (1 - idle / total), 2)
        if interval and self._process and proc and proc.cpu_s >= self._process.cpu_s:
            cores = (proc.cpu_s - self._process.cpu_s) / interval
            if self._cores:
                cores = min(self._cores, cores)
                proc_pct = round(100 * cores / self._cores, 2)
        self._last, self._system, self._process = now, system, proc
        total, available = memory or (None, None)
        return {
            "interval_s": round(interval, 3) if interval else None,
            "system_cpu_pct": system_pct,
            "memory_total_mib": _mib(total), "memory_available_mib": _mib(available),
            "memory_used_mib": _mib(total - available) if memory else None,
            "memory_used_pct": round(100 * (1 - available / total), 2) if memory else None,
            "process_cpu_s": round(proc.cpu_s, 4) if proc else None,
            "process_cpu_pct": proc_pct,
            "process_cpu_cores": round(cores, 3) if cores is not None else None,
            "working_set_mib": _mib(proc.working_set) if proc else None,
            "peak_working_set_mib": _mib(proc.peak_working_set) if proc else None,
            "private_mib": _mib(proc.private) if proc else None,
            "page_faults": proc.faults if proc else None,
        }
