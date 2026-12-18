"""工作流清单、节点检查点和可分页回放的事件。启动时只读，首次执行才写目录。"""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime,timezone
from pathlib import Path

from engine.adapters.state import atomic_json,current_version
from engine.application.workflow_plan import Plan,digest


def now():
    return datetime.now(timezone.utc).isoformat()


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


class WorkflowStore:
    def __init__(self,data):
        self.root = data.resolve()/"workflows/runs"
        self._cursor = None

    def folder(self,run_id):
        if not re.fullmatch(r"[0-9a-f]{32}",run_id):
            raise ValueError("无效的运行编号")
        path = self.root/run_id
        if path.resolve()!=path:
            raise ValueError("工作流记录位置已变化")
        return path

    def start(self,run_id,plan):
        path = self.folder(run_id)
        path.mkdir(parents=True)
        data = plan.to_dict()
        atomic_json(path/"plan.json", {"digest":digest(data),"data":data})
        return path

    def plan(self,run_id):
        data = read(self.folder(run_id)/"plan.json")
        if digest(data["data"])!=data["digest"]:
            raise ValueError("原执行计划校验失败，请重新规划")
        return Plan.load(data["data"])

    def save(self,state):
        atomic_json(self.folder(state["run_id"])/"state.json",state)

    def state(self,run_id,active=None):
        state = read(self.folder(run_id)/"state.json")
        if state.get("run_id")!=run_id:
            raise ValueError("工作流记录无效")
        if active!=run_id and state["status"]=="running":
            state["status"]="interrupted"
            for key,status in state["nodes"].items():
                if status not in ("success","failed","blocked"):
                    state["nodes"][key]="cancelled"
        return state

    def recent(self, active):
        runs,issues=[],[]
        if self.root.is_dir():
            files = sorted(self.root.glob("*/state.json"),key=lambda p:p.stat().st_mtime,reverse=True)
            for file in files[:50]:
                try:
                    state = self.state(file.parent.name,active)
                    runs.append({k:state[k] for k in ("run_id","attempt","name","time","status","seq","concurrency")})
                except (KeyError,ValueError,OSError) as exc:
                    issues.append(f"{file.name} · {exc}")
        return {"runs":runs,"problems":issues}

    def events(self,run_id):
        path = self.folder(run_id)/"events.jsonl"
        if path.is_file():
            with path.open("rb") as stream:
                for raw in stream:
                    if raw.endswith(b"\n"):
                        yield json.loads(raw)

    def replay(self,run_id,after_seq=0,limit=200):
        rows = []
        size = 0
        if not 1<=limit<=500:
            raise ValueError("每页事件数应在 1–500 之间")
        path = self.folder(run_id)/"events.jsonl"
        if not path.is_file():
            return {"events":[],"more":False}
        # 历史页顺序加载。仅缓存已返回整行后的偏移，不持有句柄或整段日志。
        # 切换记录、截断、替换或追加均回退到顺序扫描。恢复校验始终读取完整日志。
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            stamp = (run_id,stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns)
            cursor = self._cursor
            if cursor and cursor[0]==stamp and cursor[1]<=after_seq:
                stream.seek(cursor[2])
            for raw in stream:
                if not raw.endswith(b"\n"):
                    break
                if len(rows)==limit or size>1024*1024:
                    self._cursor = (stamp,rows[-1]["seq"],stream.tell()-len(raw))
                    return {"events":rows,"more":True}
                event = json.loads(raw)
                if event["seq"]<=after_seq:
                    continue
                rows.append(event)
                size+=len(raw)
        return {"events":rows,"more":False}

    @staticmethod
    def append(path,row):
        raw = (json.dumps(row,allow_nan=False,ensure_ascii=False,separators=(",",":"))+"\n").encode("utf-8")
        with (path/"events.jsonl").open("ab") as file:
            file.write(raw)
            file.flush()
            if row["type"] in ("committing","committed","finished","succeeded"):
                os.fsync(file.fileno())

    def resume(self,run_id):
        """只认已落盘的提交记录，半行尾记录截断前留副本。未能确定提交状态时拒绝重写。"""
        log = self.folder(run_id)/"events.jsonl"
        if log.exists() and log.stat().st_size:
            with log.open("r+b") as stream:
                stream.seek(-1,2)
                if stream.read(1)!=b"\n":
                    stream.seek(0)
                    data = stream.read()
                    offset = data.rfind(b"\n")+1
                    log.with_suffix(".incomplete").write_bytes(data[offset:])
                    stream.truncate(offset)
        outputs = {}
        pending = {}
        seq = 0
        for e in self.events(run_id):
            if e["seq"]!=seq+1:
                raise ValueError("工作流日志不连续，请核对已写文件")
            seq = e["seq"]
            if e["type"]=="committing":
                pending[e["payload"]["path"]] = e["payload"]["before"]
            if e["type"]=="committed":
                receipt = e["payload"]
                outputs[receipt["path"]] = {"node_id":e["node_id"],**receipt}
                pending.pop(receipt["path"],None)
        for path,before in pending.items():
            if current_version(path)!=before:
                raise ValueError(f"中断时可能已写入该文件，请先核对 {path}")
        for path,item in outputs.items():
            if current_version(path)!=item["version"]:
                raise ValueError(f"已提交的上游文件已变化或移走，请重新规划 {path}")
        return seq,outputs

    @staticmethod
    def scratch(path):
        stage = path/"stage"
        if stage.resolve()!=stage:
            raise ValueError("工作流临时目录已重定向")
        return stage

    @classmethod
    def purge(cls,path,number=None):
        stage = cls.scratch(path)
        directory = stage if number is None else stage/str(int(number))
        if directory.is_dir() and directory.resolve()==directory and directory.is_relative_to(path):
            shutil.rmtree(directory)
