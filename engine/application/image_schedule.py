"""普通批次由一个协调线程发事件。最多提前编码下一张，提交等待上一张的回执。"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic

from engine.adapters.image_budget import image_cost, MIB
from engine.adapters.memory import available_bytes


def _attempt(process, item, commit_gate):
    try:
        return process(item, commit_gate), None
    except Exception as exc:
        return None, exc


def run_ordered(targets, begin, process, settle, stop, *, parallel):
    if not parallel:
        for item in targets:
            if stop.is_set():
                break
            started = monotonic()
            begin(item)
            settle(item, started, *_attempt(process, item, None))
        return

    # 给预览、系统和驱动留出空间。内存紧张时自动退回单项执行。
    budget = max(1, min(1024*MIB, available_bytes()//3))
    pending = deque()
    used = 0

    def finish_first():
        nonlocal used
        item, start, cost, future, published = pending.popleft()
        try:
            settle(item, start, *future.result())
        except BaseException:
            stop.set()
            raise
        finally:
            used -= cost
            published.set()

    with ThreadPoolExecutor(max_workers=2, thread_name_prefix="encode") as pool:
        try:
            for item in targets:
                if stop.is_set():
                    break
                if len(pending) >= 2 or used >= budget:
                    finish_first()
                if stop.is_set():
                    break
                cost = image_cost(item, budget)
                while pending and used + cost > budget:
                    finish_first()
                if stop.is_set():
                    break
                start = monotonic()
                begin(item)
                gate = pending[-1][-1].wait if pending else None
                future = pool.submit(_attempt, process, item, gate)
                pending.append((item, start, cost, future, Event()))
                used += cost
            while pending:
                finish_first()
        finally:
            if pending:
                stop.set()
                for _, _, _, _, published in pending:
                    published.set()
