"""单一执行者拥有本轮状态。请求线程只负责排队、请求取消与检查任务身份。"""
import logging
import os
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from threading import Event, Lock
from time import monotonic
from uuid import uuid4

from core.diagnostics import describe_error
from core.matting.trace import matting_context
from .image_schedule import MattingPipeline, run_ordered
from engine.domain.batch import Plan, Session
from engine.features.registry import check_resources
from engine.adapters.state import current_version, version
from engine.adapters.output_commit import check_source
from engine.adapters.transparent import load_source, write_result


class Batches:
    def __init__(self, process: Callable, journals, publish: Callable, store, resumable, validate=None, *,
                 parallel=False, features=None, protect_target=None):
        self._parallel = parallel
        self._features = features
        self._protect_target = protect_target
        self._validate = validate
        self._process = process
        self._journals = journals
        self._store = store
        self._resumable = resumable
        self._sessions = {s.plan.feature_id: s for s in store.restore()}
        self._pending_paths: set[Path] | None = None
        self._publish = publish
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="image")
        self._active = None
        self._stop: Event | None = None
        self._lock = Lock()

    def start(self, plan: Plan, confirm_overwrite=False, replace_unfinished=False):
        with self._lock:
            if self._stop:
                raise ValueError("已有任务在运行")
            previous = self._sessions.get(plan.feature_id)
            if previous and previous.unfinished and not replace_unfinished:
                raise ValueError("上一批仍有失败或未完成项，需确认替换")
            if plan.policy.overwrite and not confirm_overwrite:
                raise ValueError("请核对清单并确认覆盖")
            return self._launch(Session(deepcopy(plan)), plan.targets, "start")

    def _require_latest(self, session_id, job_id):
        session = next((s for s in self._sessions.values() if s.session_id == session_id), None)
        if not session or (session.session_id, session.latest_job) != (session_id, job_id):
            raise ValueError("任务不存在或该轮次已过期")
        return session

    def resume(self, session_id: str, job_id: str, mode: str):
        with self._lock:
            session = self._require_latest(session_id, job_id)
            if self._stop:
                raise ValueError("请等待本轮结束")
            if session.plan.feature_id not in self._resumable:
                raise ValueError("该功能按整批执行，请重新开始")
            targets = session.remaining(mode)
            if not targets:
                raise ValueError("没有符合条件的条目")
            return self._launch(session, targets, mode)

    def cancel(self, session_id: str, job_id: str):
        with self._lock:
            session = self._require_latest(session_id, job_id)
            if self._active != session.plan.feature_id:
                return {"cancelling": False}
            if self._stop:
                self._stop.set()
            return {"cancelling": self._stop is not None}

    @property
    def busy(self):
        return self._stop is not None

    def needs_source(self, path: Path):
        """同功能的续跑记录按路径持久化。重新导入后不能只检查旧条目 ID。"""
        with self._lock:
            if self._stop:
                return True
            # 批量改名时只展开一次上次任务，避免逐张重复遍历整批。
            if self._pending_paths is None:
                pending = set()
                for feature, session in self._sessions.items():
                    if feature not in self._resumable or not session.unfinished:
                        continue
                    pending.update(Path(asset) for asset in session.plan.resources)
                    pending.update(Path(item.source) for item in session.plan.targets
                                   if session.status[item.entry_id] != "success")
                self._pending_paths = pending
            return path in self._pending_paths

    def summaries(self):
        with self._lock:
            return {"sessions": [
                {"session_id": s.session_id, "job_id": s.latest_job, "feature_id": feature,
                 "jobs": s.jobs.copy(), "interrupted": s.interrupted,
                 "uncertain": s.uncertain.copy(), "running": feature == self._active,
                 "overwrite": s.plan.policy.overwrite, "counts": s.counts(s.plan.targets)}
                for feature, s in self._sessions.items()
            ], "problems": self._store.problems.copy()}

    def snapshot(self, session_id, job_id, offset=0, limit=None):
        from dataclasses import replace

        with self._lock:
            session = self._require_latest(session_id, job_id)
            targets = session.plan.targets
            if not 0 <= offset < len(targets) or (limit is not None and limit < 1):
                raise ValueError("批次快照分页范围无效")
            stop = len(targets) if limit is None else min(offset + limit, len(targets))
            page = replace(session.plan, targets=targets[offset:stop])
            return {**page.describe(), "policy": asdict(page.policy), "options": page.options,
                    "states": {t.entry_id: session.status[t.entry_id] for t in page.targets},
                    **({"next_offset": stop} if stop < len(targets) else {})}

    def close(self):
        with self._lock:
            if self._stop:
                self._stop.set()
        self._pool.shutdown(wait=True)
        for journal in self._journals.values():
            journal.close()

    def _launch(self, session, targets, mode):
        if self._validate:
            self._validate(session.plan)
        job_id = uuid4().hex
        feature = session.plan.feature_id
        self._journals[feature].open_job(job_id, reset_current=mode == "start")
        session.jobs.append(job_id)
        try:
            self._store.save(session)
        except Exception:
            session.jobs.pop()
            raise
        previous = session.latest_job
        session.latest_job = job_id
        session.interrupted = False
        self._sessions[feature] = session
        self._pending_paths = None
        self._active = feature
        self._stop = Event()
        ids = {"job_id": job_id, "session_id": session.session_id}
        self._pool.submit(self._run, session, targets, mode, previous, ids, self._stop)
        return ids.copy()

    def _run(self, session, targets, mode, previous, ids, stop):
        seq = 0
        plan = session.plan
        runtime = getattr(self._features, "runtime", None)
        level = getattr(runtime, "settings", {}).get("batchAcceleration", "standard")
        started = monotonic()
        journal_error = None
        scheduling_error = None

        def emit(kind, payload, target=None):
            nonlocal seq, journal_error
            seq += 1
            event = {
                **ids, "feature_id": plan.feature_id, "seq": seq, "type": kind,
                "time": datetime.now(timezone.utc).isoformat(),
                "entry_id": target.entry_id if target else None, "payload": payload,
            }
            try:
                self._journals[plan.feature_id].append(event)
            except Exception as exc:
                logging.exception("写入任务日志失败")
                journal_error = describe_error(exc, path=self._journals[plan.feature_id].directory)
                stop.set()
                event["payload"]["log_error"] = journal_error
            if kind == "finished":
                # 终态落盘后才可重置 current.log。投递时不持锁，避免与请求线程互等。
                if journal_error:
                    payload["status"] = "failed"
                with self._lock:
                    self._stop = None
                    self._active = None
            try:
                self._publish(event)
            except Exception:
                logging.exception("推送任务事件失败，可从日志回放")
                stop.set()

        try:
            emit("started", {
                "batch_acceleration": level,
                "plan_id": plan.plan_id, "mode": mode, "previous_job_id": previous or None,
                "count": len(targets), "options": deepcopy(plan.options),
                "policy": asdict(plan.policy), "runtime": plan.runtime, "batch_count": len(plan.targets),
            })
            def begin_item(target):
                session.status[target.entry_id] = "running"
                emit("processing", {"source": target.source, "order": target.order,
                                    "target": target.path, "extra": target.extra,
                                    "group_count": len(target.members)}, target)

            def process(target, gate):
                if stop.is_set():
                    raise InterruptedError("本轮已停止")
                check_resources(plan.resources)
                with matting_context(source="batch", job_id=ids["job_id"], entry_id=target.entry_id, stop=stop):
                    return self._process(
                        plan.feature_id, target, deepcopy(plan.options), confirm_overwrite=plan.policy.overwrite,
                        cancelled=stop.is_set, **({"before_commit": gate} if gate else {}),
                    )

            def settle(target, begin, result, exc):
                key = target.entry_id
                if isinstance(exc, InterruptedError):
                    session.status[key] = "cancelled"
                    stop.set()
                    emit("interrupted", {"order": target.order}, target)
                elif exc is not None:
                    logging.getLogger(__name__).debug("任务失败 job=%s entry=%s",ids["job_id"],key,exc_info=exc)
                    session.status[key] = "failed"
                    emit("failed", {
                        "stage": "process", "reason": describe_error(exc), "retryable": plan.feature_id in self._resumable,
                        "source": target.source, "target": target.path,
                        "order": target.order, "elapsed_ms": round((monotonic() - begin) * 1000),
                    }, target)
                else:
                    session.status[key] = "success"
                    result["source_version"] = version(target.source_stamp)
                    result["source"] = target.source
                    for field, name in (("path", "output_version"), ("matting_path", "matting_version")):
                        if result.get(field):
                            try:
                                result[name] = current_version(result[field])
                            except (ValueError, OSError) as exc:
                                result.setdefault("warnings", []).append(describe_error(
                                    exc, path=result[field], action="已提交，无法核对版本"))
                    emit("succeeded", {
                        **result, "order": target.order,
                        "elapsed_ms": round((monotonic() - begin) * 1000),
                    }, target)

            parallel = (self._parallel and level != "off" and len(targets) > 1
                        and not plan.policy.overwrite and (os.cpu_count() or 1) > 1)
            pipeline = None
            if parallel and self._features and plan.feature_id == "transparent_image":
                def load(target):
                    self._protect_target(target)
                    check_resources(plan.resources)
                    check_source(target)
                    return load_source(target.source)

                def save(target, image, details, gate):
                    check_resources(plan.resources)
                    self._protect_target(target)
                    return write_result(target, image, details, plan.options, cancelled=stop.is_set,
                                        before_commit=gate)

                pipeline = MattingPipeline(self._features.compute, load, save)
            with matting_context(source="batch", job_id=ids["job_id"]):
                run_ordered(targets, begin_item, process, settle, stop, parallel=parallel, level=level,
                            feature=plan.feature_id, options=plan.options, matting=pipeline)
        except Exception as exc:
            logging.exception("批次调度失败")
            scheduling_error = describe_error(exc)
            for target in targets:
                if session.status[target.entry_id] == "running":
                    session.status[target.entry_id] = "cancelled"
                    emit("interrupted", {"order": target.order}, target)
        finally:
            counts = session.counts(targets)
            whole = session.counts(plan.targets)
            if journal_error or scheduling_error:
                status = "failed"
            elif stop.is_set() and counts["unfinished"]:
                status = "cancelled"
            else:
                status = "failed" if counts["failed"] else "completed"
            emit("finished", {
                "status": status, "round": counts, "batch": whole,
                "elapsed_ms": round((monotonic() - started) * 1000),
                **({"log_error": journal_error} if journal_error else {}),
                **({"reason": scheduling_error} if scheduling_error else {}),
            })
