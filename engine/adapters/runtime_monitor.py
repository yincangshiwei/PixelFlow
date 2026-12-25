"""工作台资源读数和抠图常驻进程管理。驱动查询不阻塞引擎请求线程。"""
from __future__ import annotations

import ctypes
import os
import threading
import time
from functools import cached_property

from core.diagnostics import describe_error
from core.matting import inference
from core.matting.telemetry import hardware_info
from .resources import _times
from .transparent import prepare_matting_device


def _usage(total, free):
    if total > 0 and 0 <= free <= total:
        return {"total": total, "used": total - free}


def _memory():
    try:
        if os.name == "nt":
            data = (ctypes.c_ulonglong * 8)()
            data[0] = ctypes.sizeof(data)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(data)):
                return _usage(data[1], data[2])
        elif os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo", encoding="ascii") as file:
                values = {row.split(":")[0]: int(row.split()[1])*1024 for row in file
                          if row.startswith(("MemTotal:", "MemAvailable:"))}
            return _usage(values["MemTotal"], values["MemAvailable"])
    except (AttributeError, OSError, KeyError, ValueError, IndexError):
        pass
    return None


def _cpu(previous, current):
    if previous and current:
        idle, total = (a-b for a,b in zip(current, previous))
        if total > 0 and 0 <= idle <= total:
            return round(100 * (1 - idle/total))


class _VideoMemory(ctypes.Structure):
    _fields_ = [(name, ctypes.c_ulonglong) for name in ("total", "free", "used")]


class _Nvidia:
    """只用系统驱动提供的 NVML，无驱动或无独显时返回空，不运行外部命令。"""
    def __init__(self):
        self.lib = None
        self.handle = ctypes.c_void_p()
        self.name = ""
        try:
            # Windows 只从系统目录装载，避免搜索工作目录。
            lib = (ctypes.CDLL("nvml.dll", winmode=0x800) if os.name == "nt"
                   else ctypes.CDLL("libnvidia-ml.so.1"))
            if lib.nvmlInit_v2():
                return
            self.lib = lib
            name = ctypes.create_string_buffer(128)
            if (lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(self.handle))
                    or lib.nvmlDeviceGetName(self.handle, name, len(name))):
                self.close()
            else:
                self.name = name.value.decode("utf-8", errors="replace")
        except (OSError, AttributeError):
            self.close()

    def read(self):
        try:
            data = _VideoMemory()
            if self.lib and not self.lib.nvmlDeviceGetMemoryInfo(self.handle, ctypes.byref(data)):
                if values := _usage(data.total, data.free):
                    return {**values, "name": self.name}
        except (OSError, AttributeError):
            pass
        return None

    def close(self):
        if self.lib:
            try:
                self.lib.nvmlShutdown()
            except (OSError, AttributeError):
                pass
            self.lib = None


class RuntimeMonitor:
    def __init__(self, runtime, compute, busy):
        self.runtime = runtime
        self.compute = compute
        self.busy = busy
        self._ticks = _times()
        self._gpu = None
        self._sample = False
        self._hidden = False
        self._wake = threading.Event()
        self._closed = False
        self._thread = None

    def _signal(self):
        if not self._thread:
            self._thread = threading.Thread(target=self._run, name="runtime-monitor", daemon=True)
            self._thread.start()
        self._wake.set()

    @cached_property
    def _hardware(self):
        # 启动时窗口可能仍隐藏。静态信息随引擎缓存，不依赖显存监控或模型会话。
        try:
            return hardware_info()
        except Exception:
            return None

    def visibility(self, hidden):
        self._hidden = hidden
        self._ticks = _times()
        self._gpu = None
        self._signal()
        return {"session": inference.resident_matting_model()[0], "hardware": self._hardware}

    def snapshot(self):
        now = _times()
        cpu = _cpu(self._ticks, now)
        self._ticks = now
        if not self._hidden:
            self._sample = True
            self._signal()
        return {"cpu": cpu, "memory": _memory(), "gpu": self._gpu,
                "session": inference.resident_matting_model()[0]}

    def matting(self, model, action):
        with self.compute:
            try:
                if self.busy():
                    raise ValueError("请等待当前任务结束")
                if action == "load":
                    self.runtime.require_model(model)
                    prepare_matting_device({"matting_model": model})
                    inference.ensure_matting_session_ready(model, refresh=False)
                else:
                    inference.shutdown_matting_workers()
                return {"session": inference.resident_matting_model()[0], "error": ""}
            except Exception as exc:
                return {"session": inference.resident_matting_model()[0], "error": describe_error(exc)}

    def _release_if_idle(self):
        policy = self.runtime.settings["mattingIdle"]
        if (policy == "off" or (policy == "hidden" and not self._hidden)
                or self.busy() or not self.compute.acquire(blocking=False)):
            return
        try:
            session, last = inference.resident_matting_model()
            if session and not self.busy() and (self._hidden if policy == "hidden"
                                                else time.monotonic() - last >= int(policy)*60):
                inference.shutdown_matting_workers()
        finally:
            self.compute.release()

    def _run(self):
        driver = None
        try:
            while not self._closed:
                self._wake.wait(3)
                self._wake.clear()
                if self._closed:
                    break
                self._release_if_idle()
                if self._hidden:
                    if driver:
                        driver.close()
                        driver = None
                elif self._sample:
                    self._sample = False
                    if driver is None:
                        driver = _Nvidia()
                    self._gpu = driver.read()
        finally:
            if driver:
                driver.close()

    def close(self):
        self._closed = True
        self._wake.set()
        if self._thread:
            self._thread.join(timeout=2)
