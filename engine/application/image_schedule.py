"""批次线程统一派发、回收和记录结果。读图、处理和编码共用一份在途预算。"""
from __future__ import annotations

from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Condition, Event
from time import monotonic
from typing import Callable

from core.processors.transparent_processor import TransparentImageProcessor
from core.matting.trace import matting_context
from engine.adapters.image_budget import image_cost
from engine.adapters.memory import available_bytes
from engine.adapters.resources import cpu_limit, memory_budget
from engine.adapters.transparent import prepare_matting_device


class _Stages:
    """共享裁边和画布的 CPU 额度。大画布的临时缓冲比 Alpha 投影更占内存。"""
    def __init__(self, share, stop, level, infer):
        self.share, self.stop, self.level, self.infer = share, stop, level, infer
        self.changed = Condition()
        self.busy = self.used = 0

    @contextmanager
    def acquire(self, name, size):
        cost = size[0] * size[1] * (24 if name == "layout" else 10)
        with self.changed:
            while self.busy and not self.stop.is_set():
                limit, budget = _limits("transparent_image", self.share, self.infer, self.level)
                if self.busy < limit and self.used + cost <= budget:
                    break
                self.changed.wait(.1)
            if self.stop.is_set():
                raise InterruptedError("处理已取消")
            self.used += cost
            self.busy += 1
        try:
            yield
        finally:
            with self.changed:
                self.used -= cost
                self.busy -= 1
                self.changed.notify_all()


@dataclass
class MattingPipeline:
    compute: object
    load: Callable
    save: Callable
    processor: TransparentImageProcessor = field(default_factory=TransparentImageProcessor)
    preferred: int = field(default=1, init=False)

    def prepare(self, item, options, stop):
        if stop.is_set():
            raise InterruptedError("已停止读图")
        image = self.load(item)
        return image, self.processor.prepare_matting(image, options)

    def transform(self, name, pair, options, stages):
        img, details = pair
        if name == "trim":
            with stages.acquire(name, img.size):
                return self.processor.trim_stage(img, options, details)
        with stages.acquire(name, (options["canvas_w"], options["canvas_h"])):
            return self.processor.layout_stage(img, options, details)

    def finish(self, item, pair, options, gate, stop, stages):
        if stop.is_set():
            raise InterruptedError("已停止处理")
        if pair is None:
            # 裁边、画布可独立走同一批量通道，完全不启动模型或占用设备锁。
            source = self.load(item)
            pair = source, {"original_size": source.size, "color_conversion": source.info.get("color_conversion", "")}
            del source
        if stages.level == "high":
            pair = self.transform("trim", pair, options, stages)
            if options.get("enable_layout"):
                pair = self.transform("layout", pair, options, stages)
        if stop.is_set():
            raise InterruptedError("已停止写出")
        return self.save(item, *pair, gate)

    def infer(self, waiting, options, stop):
        """只在模型调用期间持有设备锁。批次失败后逐张定位，避免整组丢失。"""
        count = len(waiting)
        if options.get("enable_matting") and not stop.is_set():
            with self.compute:
                if not stop.is_set():
                    prepare_matting_device(options)
                    count = self.processor.preferred_matting_batch_size(options)
                    self.preferred = count
        group = [waiting.popleft() for _ in range(min(len(waiting), max(1, count)))]
        valid, sources, plans = [], [], []
        for slot in group:
            try:
                image, plan = slot.future.result()
                if stop.is_set():
                    raise InterruptedError("抠图已取消")
                if not options.get("enable_matting"):
                    slot.pair = image, {"original_size": image.size, "color_conversion": image.info.get("color_conversion", "")}
                    continue
                sources.append(image)
                plans.append(plan)
                valid.append(slot)
            except Exception as exc:
                slot.error = exc
            finally:
                slot.future = None
        if not valid:
            return group

        def predict(images, prepared, slots):
            ids = [getattr(slot.target, "entry_id", slot.target if isinstance(slot.target, int) else None)
                   for slot in slots]
            with self.compute, matting_context(group_entries=ids, stop=stop):
                if stop.is_set():
                    raise InterruptedError("抠图已取消")
                # 等待读图期间，预览可能刚使用过其他模型。
                prepare_matting_device(options)
                result = self.processor.matting_many(images, [options]*len(images), plans=prepared)
                if len(result) != len(images):
                    raise ValueError("抠图结果数量异常")
                return result

        try:
            predictions = predict(sources, plans, valid)
            for slot, pair in zip(valid, predictions):
                slot.pair = pair
        except Exception as exc:
            if len(valid) == 1 or isinstance(exc, InterruptedError):
                for slot in valid:
                    slot.error = exc
            else:
                for slot, source in zip(valid, sources):
                    try:
                        slot.pair, = predict([source], None, [slot])
                    except Exception as single_error:
                        slot.error = single_error
        for source, slot in zip(sources, valid):
            if slot.pair:
                slot.pair[1]["color_conversion"] = source.info.get("color_conversion", "")
        return group

    def standard_group(self, waiting, options, stages, pool):
        """同一小组只执行一个阶段，不缓存整批原图，也不需要将中间图写回磁盘。"""
        wait([slot.future for slot in waiting])
        group = []
        while waiting:
            group.extend(self.infer(waiting, options, stages.stop))
        for name in ("trim", "layout"):
            if name == "layout" and not options.get("enable_layout"):
                continue
            for slot in group:
                if slot.error is None:
                    slot.future = pool.submit(self.transform, name, slot.pair, options, stages)
                    slot.pair = None
            for slot in group:
                if slot.future is not None:
                    try:
                        slot.pair = slot.future.result()
                    except Exception as exc:
                        slot.error = exc
                    slot.future = None
        return group


@dataclass
class _Slot:
    target: object
    cost: int
    start: float = field(default_factory=monotonic)
    published: Event = field(default_factory=Event)
    future: Future | None = None
    pair: tuple | None = None
    error: Exception | None = None


def _limits(feature, share, pipeline, level):
    # AI 抠图两档共用保守的在途、内存及核心数上限。高级档只改变步骤衔接时机。
    if pipeline:
        level = "standard"
    budget = max(1, memory_budget(available_bytes(), level)//share)
    workers = max(1, cpu_limit(level)//share)
    # 模型进程互斥。限制预读深度，保留空间给下一组输入和上一组输出。
    if pipeline:
        workers = min(workers, 6)
    elif feature == "upscale":
        workers = min(workers, 3)
    elif feature == "img2doc":
        workers = min(workers, 4)
    return workers, budget


def run_ordered(targets, begin, process, settle, stop, *, parallel, feature="", options=None,
                share=1, cost=None, matting=None, level="standard"):
    """只允许前序已提交并记入日志的任务放行后续写入，取消时回收已派发项。"""
    if not parallel or level == "off" or len(targets) < 2:
        for target in targets:
            if stop.is_set():
                break
            start = monotonic()
            begin(target)
            try:
                result = process(target, None)
            except Exception as exc:
                settle(target, start, None, exc)
            else:
                settle(target, start, result, None)
        return

    options = options or {}
    share = max(1, share)
    grouped = matting is not None and level == "standard"
    infer = matting is not None and options.get("enable_matting", False)
    stages = _Stages(share, stop, level, infer)
    pending, waiting = deque(), deque()
    used = index = 0
    exclusive = False
    aborted = Event()

    def settle_first():
        nonlocal used, exclusive
        slot = pending.popleft()
        used -= slot.cost
        exclusive = False
        try:
            result = None
            if slot.error is None:
                try:
                    result = slot.future.result()
                except Exception as exc:
                    slot.error = exc
            settle(slot.target, slot.start, result, slot.error)
        except Exception:
            aborted.set()
            raise
        finally:
            slot.published.set()

    def submit(slot):
        previous = pending[-1].published if pending else None

        def gate():
            if previous:
                previous.wait()
            if aborted.is_set():
                raise InterruptedError("调度已中止")

        if slot.error is None:
            if matting:
                slot.future = pool.submit(matting.finish, slot.target, slot.pair, options, gate, stop, stages)
                slot.pair = None
            else:
                slot.future = pool.submit(process, slot.target, gate)
        pending.append(slot)

    # 预取不能与排队等待提交的编码任务互相占住线程。两者的图像总数仍共用 limits。
    with ThreadPoolExecutor(max_workers=32, thread_name_prefix="image-work") as pool, \
            ThreadPoolExecutor(max_workers=3, thread_name_prefix="image-read") as readers:
        try:
            while pending or waiting or (index < len(targets) and not stop.is_set()):
                if grouped and pending:
                    settle_first()
                    continue
                limit, budget = _limits(feature, share, infer, level)
                while (index < len(targets) and not stop.is_set() and not exclusive
                       and len(pending)+len(waiting) < limit):
                    target = targets[index]
                    required = cost(target, budget) if cost else image_cost(target, budget, feature, options)
                    if used and used + required > budget:
                        break
                    slot = _Slot(target, required)
                    begin(target)
                    exclusive = required >= budget
                    used += required
                    index += 1
                    if infer or grouped:
                        slot.future = (pool if grouped else readers).submit(matting.prepare, target, options, stop)
                        waiting.append(slot)
                    else:
                        submit(slot)

                # 回收一项往往只腾出一个名额。还有未读输入时，尽量凑齐上一轮建议的
                # 模型批量再推理，避免流水线跑到一半退化成逐张处理。尾批不等。
                refill = (infer and not grouped and index < len(targets)
                          and len(waiting) < matting.preferred and not stop.is_set())
                if pending and (not waiting or refill or pending[0].error or pending[0].future.done() or used > budget):
                    settle_first()
                elif waiting:
                    if stop.is_set():
                        slot = waiting.popleft()
                        slot.future.cancel()
                        slot.error = InterruptedError("本轮已停止")
                        submit(slot)
                    elif grouped:
                        for slot in matting.standard_group(waiting, options, stages, pool):
                            submit(slot)
                    else:
                        for slot in matting.infer(waiting, options, stop):
                            submit(slot)
        finally:
            # 工作流节点抛错时仅中止本节点，不影响无依赖的分支。
            aborted.set()
            for slot in (*pending, *waiting):
                if slot.future is not None:
                    slot.future.cancel()
                slot.published.set()
