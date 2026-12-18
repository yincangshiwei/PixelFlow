"""逐轮事件先追加到磁盘再投递。即使界面重连也可按序号读取。"""
from collections import OrderedDict
import json
import os
import re
from datetime import datetime
from pathlib import Path
from threading import Lock
from time import monotonic


class Journal:
    def __init__(self, data_dir: Path, feature_id: str):
        self.directory = data_dir / "logs" / feature_id
        self.jobs = self.directory / "jobs"
        self.history = self.directory / "history"
        self._lock = Lock()
        self._offsets = OrderedDict()
        self._cursors = OrderedDict()
        self._streams = {}
        self._last_flush = 0.0

    def _release(self):
        streams, self._streams = self._streams, {}
        first = None
        for stream in streams.values():
            try:
                stream.close()
            except OSError as exc:
                first = first or exc
        if first:
            raise first

    def close(self):
        with self._lock:
            self._release()

    def _index(self, event, offset):
        if event.get("type") == "succeeded":
            key = (event["session_id"], event["job_id"], event["entry_id"])
            self._offsets[key] = offset
            if len(self._offsets) > 32768:
                self._offsets.popitem(last=False)

    def open_job(self, job_id: str, *, reset_current: bool):
        self.close()
        self.jobs.mkdir(parents=True, exist_ok=True)
        self.history.mkdir(parents=True, exist_ok=True)
        (self.jobs / f"{job_id}.jsonl").touch(exist_ok=False)
        if reset_current:
            (self.directory / "current.log").write_text("", encoding="utf-8")

    def append(self, event: dict):
        line = json.dumps(event, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        data = (line + "\n").encode("utf-8")
        today = datetime.now().date().isoformat()
        job = self.jobs / f"{event['job_id']}.jsonl"
        paths = (job, self.directory / "current.log", self.history / f"{today}.log")
        kind = event.get("type")
        with self._lock:
            try:
                # 跨午夜切换历史文件。任务记录始终先落盘，两个展示副本按组刷新。
                for old in self._streams.keys() - set(paths):
                    self._streams.pop(old).close()
                flush = kind in ("started", "finished", "failed", "interrupted") or monotonic()-self._last_flush >= .10
                for path in paths:
                    if path not in self._streams:
                        self._streams[path] = path.open("ab")
                    stream = self._streams[path]
                    offset = stream.tell() if path == job else 0
                    stream.write(data)
                    if path == job:
                        stream.flush()
                        if kind in ("processing", "succeeded", "finished"):
                            os.fsync(stream.fileno())
                        self._index(event, offset)
                    elif flush:
                        stream.flush()
                if flush:
                    self._last_flush = monotonic()
                if kind in ("finished", None):
                    self._release()
            except Exception:
                self._release()
                raise

    def iter_events(self, job_id, *, tolerate_truncated=False):
        if not re.fullmatch("[a-f0-9]{32}", job_id):
            raise ValueError("无效的任务编号")
        with self._lock, (self.jobs / f"{job_id}.jsonl").open("rb") as stream:
            for seq, line in enumerate(stream, 1):
                if tolerate_truncated and not line.endswith(b"\n"):
                    return
                event = json.loads(line)
                if event["job_id"] != job_id or event["seq"] != seq:
                    raise ValueError("日志序号或任务编号不连续")
                self._index(event, stream.tell()-len(line))
                yield event

    def result(self, session_id, job_id, entry_id):
        if not re.fullmatch("[a-f0-9]{32}", job_id):
            raise ValueError("无效的任务编号")
        key = (session_id, job_id, entry_id)
        with self._lock:
            offset = self._offsets.get(key)
            if offset is not None:
                with (self.jobs / f"{job_id}.jsonl").open("rb") as stream:
                    stream.seek(offset)
                    line = stream.readline()
                if line.endswith(b"\n"):
                    event = json.loads(line)
                    if (event.get("session_id"), event.get("job_id"), event.get("entry_id")) == key and event.get("type") == "succeeded":
                        return event["payload"]
        # 多轮历史或索引淘汰时按磁盘上的成功回执重建。
        for event in self.iter_events(job_id, tolerate_truncated=True):
            if event["type"] == "succeeded" and event["session_id"] == session_id and event["entry_id"] == entry_id:
                return event["payload"]
        raise ValueError("本轮没有该条目的成功记录")

    def replay(self, job_id: str, after: int = 0) -> dict:
        if not re.fullmatch("[a-f0-9]{32}", job_id):
            raise ValueError("无效的任务编号")
        events = []
        size = 0
        with self._lock, (self.jobs / f"{job_id}.jsonl").open("rb") as stream:
            # 顺序翻页从上一页结尾继续。任意跳转或文件被替换时仍可从头扫描。
            info = os.fstat(stream.fileno())
            stamp = (info.st_ino, info.st_size, info.st_mtime_ns)
            cursor = self._cursors.get(job_id)
            start = 0
            if cursor and cursor[0] == stamp and cursor[1] == after:
                start = after
                stream.seek(cursor[2])
            for seq, line in enumerate(stream, start + 1):
                if not line.endswith(b"\n"):
                    break
                if seq <= after:
                    continue
                size += len(line)
                if events and (len(events) >= 100 or size > 2_000_000):
                    self._cursors[job_id] = (stamp, seq-1, stream.tell()-len(line))
                    if len(self._cursors) > 32:
                        self._cursors.popitem(last=False)
                    return {"events": events, "more": True}
                event = json.loads(line)
                if event["job_id"] != job_id or event["seq"] != seq:
                    raise ValueError("日志序号或任务编号不连续")
                events.append(event)
        return {"events": events, "more": False}
