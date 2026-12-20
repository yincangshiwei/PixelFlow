"""文件工具共享的分析快照、提交和会话内撤销。只有引擎持有可执行的清单。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

from engine.domain.output import OutputPolicy
from engine.interfaces.paging import fit_page


class FileTools:
    def __init__(self, materials, pending_source):
        self.materials = materials
        self.pending_source = pending_source
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="file-tools")
        self._stop = Event()
        self._analyzing = False
        self._job = self._future = self._plan = self._undo = None
        self._counts = (0, 0)

    @property
    def busy(self):
        return self._future is not None and not self._future.done()

    def close(self):
        self._stop.set()
        self._worker.shutdown(wait=True)

    def invalidate(self):
        self._plan = None

    def _progress(self, done, total):
        self._counts = (done, total)
        if self._stop.is_set():
            raise InterruptedError("已取消")

    def start(self, method, params):
        if self.busy:
            raise ValueError("请等待当前任务完成")
        if method == "files.analyze":
            if not params.get("entry_ids"):
                raise ValueError("请指定处理范围")
            action, args = self._analyze, params
        elif method == "files.execute":
            if not self._plan or self._plan["plan_id"] != params["plan_id"]:
                raise ValueError("清单已过期，请重新核对")
            action, args = self._write, self._plan
        else:
            if not self._undo or self._undo["undo_id"] != params["undo_id"]:
                raise ValueError("撤销记录已过期")
            action, args = self._revert, self._undo
        self.invalidate()
        self._stop.clear()
        self._job = uuid4().hex
        self._counts = (0, 0)
        self._analyzing = method == "files.analyze"
        self._future = self._worker.submit(action, **args)
        return {"job_id": self._job}

    def cancel(self, job_id):
        if job_id == self._job and (self.busy or self._analyzing):
            self._stop.set()
            if self._analyzing:
                self.invalidate()
        return {"cancelling": job_id == self._job and self._stop.is_set()}

    def status(self, check_size, job_id, offset=0):
        if job_id != self._job:
            raise ValueError("任务已过期")
        if self.busy:
            done, total = self._counts
            return {"running": True, "done": done, "total": total}
        try:
            result = self._future.result()
        except InterruptedError:
            return {"running": False, "rows": [], "cancelled": True}
        if self._analyzing and self._stop.is_set():
            self.invalidate()
            return {"running": False, "rows": [], "cancelled": True}
        rows = result["rows"]

        def page(limit):
            data = {**result, "running": False, "rows": rows[offset:offset+limit]}
            if offset+limit < len(rows):
                data["next_offset"] = offset+limit
            return data

        return fit_page(page, 512, check_size)

    def _analyze(self, tool, options, entry_ids, policy=None):
        if policy is not None:
            if tool not in ("rename", "archive", "info") or "destination" in options or "in_place" in options:
                raise ValueError("输出设置选项无效")
            policy = OutputPolicy(**policy)
            if policy.overwrite or policy.file_overwrite or policy.at_source and policy.root_dir:
                raise ValueError("输出设置选项无效")
        sources = self.materials.select(entry_ids, snapshot_only=True)
        self._progress(0, len(sources))
        if tool in ("rename", "archive"):
            from engine.features import organize
            rows = organize.analyze(tool, sources, options, self._progress, self.materials, self.pending_source, policy)
        elif tool == "dedupe":
            from engine.features import dedupe
            rows = dedupe.analyze(tool, sources, options, self._progress)
        else:
            from engine.features import inspection
            rows = inspection.analyze(tool, sources, options, self._progress, policy)
        self._progress(len(sources), len(sources))
        result = {"rows": rows}
        if tool in ("rename", "archive", "info"):
            result["plan_id"] = uuid4().hex
            self._plan = {**result, "tool": tool, "options": options, "policy": policy}
            if self._stop.is_set():
                self.invalidate()
                raise InterruptedError("已取消")
        return result

    def _write(self, tool, rows, options, plan_id, policy):
        if tool == "info":
            from engine.features import inspection
            path = inspection.export(rows, options, options.get("destination", ""), self._progress, policy)
            return {"rows": [], "output": path}
        from engine.features import organize
        completed = organize.execute(tool, rows, options, self._progress, self.materials, self.pending_source, policy)
        changes = [row for row in completed if row.get("change")]
        if changes:
            self._undo = {"undo_id": uuid4().hex, "rows": changes}
        return self._report(completed)

    def _revert(self, rows, undo_id):
        from engine.features import organize
        # 移出后重新导入是新的身份，不能对新条目重放旧撤销。
        rows = [r for r in rows if self.materials.contains_entry(r["entry_id"])]
        completed = organize.undo(rows, self._progress, self.materials, self.pending_source)
        reverted = {row["entry_id"] for row in completed if row.get("change")}
        remaining = [row for row in rows if row["entry_id"] not in reverted]
        self._undo = {"undo_id": uuid4().hex, "rows": remaining} if remaining else None
        return self._report(completed)

    def _report(self, rows):
        result = {"rows": rows, "cancelled": any(row.get("cancelled") for row in rows)}
        if self._undo:
            result["undo_id"] = self._undo["undo_id"]
        return result
