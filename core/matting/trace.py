"""抠图请求的进程外采样。仅写技术日志，不依赖抠图环境中的 torch 继续响应。"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache
import json
import logging
import time
from uuid import uuid4


_log = logging.getLogger("engine.models")
_context = ContextVar("matting_context", default={})
_stop = ContextVar("matting_stop", default=None)
_FIRST_SAMPLE = 10.0
_SAMPLE_INTERVAL = 30.0


@contextmanager
def matting_context(*, stop=None, **fields):
    """嵌套处理沿用当前任务的停止信号，日志只记录标识、尺寸和抠图选项。"""
    token = _context.set({**_context.get(), **fields})
    signal = _stop.set(stop) if stop is not None else None
    try:
        yield
    finally:
        if signal is not None:
            _stop.reset(signal)
        _context.reset(token)


def matting_stop():
    return _stop.get()


@lru_cache(maxsize=1)
def _hardware():
    from .telemetry import hardware_info
    return hardware_info()


def enabled():
    return _log.isEnabledFor(logging.INFO) and _log.hasHandlers()


class ModelTrace:
    def __init__(self, model, pid, operation, timeout, preference, device, runtime, **options):
        self.active = enabled()
        self.sampler = None
        self.started = time.monotonic()
        self.next_sample = self.started + _FIRST_SAMPLE
        self.sampled = False
        self.timeout = timeout
        self.steps = []
        self.runtime = runtime
        self.fields = dict(_context.get(), trace_id=uuid4().hex[:16], model=model,
                           operation=operation, timeout_s=timeout, requested_device=preference,
                           device=device, **options)
        if self.active:
            self.worker(pid)
            self.record("start", hardware=operation in ("load", "oneshot"))

    def worker(self, pid):
        # Windows 虚拟环境入口可能只是等待真正 Python 进程的启动器。
        if type(pid) is not int or not 0 < pid < 2**32 or self.fields.get("pid") == pid:
            return
        self.fields["pid"] = pid
        try:
            from .telemetry import ProcessSampler
            self.sampler = ProcessSampler(pid)
            self.sampler.sample()
        except Exception:
            self.sampler = None

    def mark(self, event):
        # 消息来自独立模型环境。只接受固定格式的阶段及数字尺寸。
        phase = event.get("stage")
        if not isinstance(phase, str) or not phase.isascii() or len(phase) > 48 or not phase.replace("_", "").isalnum():
            return
        self.worker(event.get("pid"))
        if len(self.steps) < 32:
            self.steps.append((phase, round(time.monotonic() - self.started, 4)))
        sizes = event.get("sizes")
        if isinstance(sizes, list) and len(sizes) <= 3 and all(
            isinstance(size, list) and len(size) == 2 and all(type(n) is int and 0 < n < 2**31 for n in size)
            for size in sizes
        ):
            self.fields["input_px"] = sizes

    def wait(self, remaining):
        if not self.active:
            return remaining
        return min(remaining, max(0, self.next_sample - time.monotonic()))

    def heartbeat(self):
        if self.active and time.monotonic() >= self.next_sample:
            self.record("waiting", hardware=not self.sampled)
            self.sampled = True
            self.next_sample = time.monotonic() + _SAMPLE_INTERVAL

    def record(self, status, *, hardware=False, reply=None):
        if not self.active:
            return
        try:
            data = dict(self.fields, status=status, elapsed_s=round(time.monotonic() - self.started, 4))
            if self.steps:
                data["stage"], data["stage_started_s"] = self.steps[-1]
                if status != "waiting":
                    data["stages_s"] = list(self.steps)
            if reply and reply.get("device") in ("cpu", "cuda"):
                data["device"] = reply["device"]
            if reply and self.fields["model"] == "ben3":
                choices = [
                    {"native": item["native"], "chosen": item["chosen"]}
                    if isinstance(item, dict) and type(item.get("native")) is int
                    and type(item.get("chosen")) is int else None
                    for item in (reply.get("items") or [reply])
                ]
                if any(choices):
                    data["candidates"] = choices
            if self.runtime:
                data["runtime"] = self.runtime
            if hardware or status in ("timeout", "failed"):
                try:
                    data["hardware"] = _hardware()
                except Exception:
                    data["hardware"] = None
            if self.sampler and status != "start":
                try:
                    data["resources"] = self.sampler.sample()
                except Exception:
                    data["resources"] = None
            _log.info("matting %s", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        except Exception:
            # 记录失败不覆盖原来的模型异常，也不阻碍正常应答。
            pass
