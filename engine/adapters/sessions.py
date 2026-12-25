"""冻结清单每轮启动时落盘，逐项进度复用追加式日志，避免每张图重写整批。"""
import json
import logging
import re
from dataclasses import asdict
from pathlib import Path

from engine.domain.output import OutputTarget, OutputPolicy, DocumentInput
from engine.domain.batch import Plan, Session
from engine.features.transparent import restore_matting_options
from .state import atomic_json, current_version, version


def load_target(data: dict) -> OutputTarget:
    fields = data.copy()
    fields["crop_box"] = tuple(fields.get("crop_box", ()))
    for k in ("source_stamp", "path_stamp", "extra_stamp", "warnings"):
        if fields[k] is not None:
            fields[k] = tuple(fields[k])
    fields["members"] = tuple(DocumentInput(m["entry_id"], m["path"],
                                            tuple(m["stamp"]) if m["stamp"] else None, m["label"])
                              for m in fields.get("members", ()))
    return OutputTarget(**fields)


class Sessions:
    def __init__(self, data_dir: Path, journals: dict):
        self.directory = data_dir / "sessions"
        self.journals = journals
        self.problems = []

    def save(self, session: Session):
        atomic_json(self.directory / (session.plan.feature_id + ".json"), {
            "version": 1, "plan": asdict(session.plan), "session_id": session.session_id,
            "jobs": session.jobs,
        })

    def restore(self):
        for feature, journal in self.journals.items():
            path = self.directory / (feature + ".json")
            if not path.exists():
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                plan = data["plan"]
                if data["version"] != 1 or plan["feature_id"] != feature:
                    raise ValueError("快照版本或功能不匹配")
                plan["targets"] = tuple(load_target(t) for t in plan["targets"])
                plan["policy"] = OutputPolicy(**plan["policy"])
                plan["options"] = restore_matting_options(feature, plan["options"])
                session = Session(Plan(**plan), session_id=data["session_id"], jobs=data["jobs"])
                if not re.fullmatch("[a-f0-9]{32}", session.session_id):
                    raise ValueError("记录缺少批次编号")
                session.latest_job = session.jobs[-1]
                for job_id in session.jobs:
                    finished = False
                    for event in journal.iter_events(job_id, tolerate_truncated=True):
                        if event["session_id"] != session.session_id or event["feature_id"] != feature:
                            raise ValueError("日志与快照不匹配")
                        key = event["entry_id"]
                        kind = event["type"]
                        if kind in {"succeeded", "failed", "processing", "interrupted"}:
                            if key not in session.status:
                                raise ValueError("快照中找不到该条目")
                            session.status[key] = {"succeeded": "success", "failed": "failed",
                                                   "processing": "running", "interrupted": "cancelled"}[kind]
                        elif kind == "finished":
                            finished = True
                session.interrupted = not finished
                for target in session.plan.targets:
                    if session.status[target.entry_id] == "running":
                        # 提交到记录成功之间可能掉电。存在未登记的变化时禁止自动重写。
                        try:
                            changed = current_version(target.path) != version(target.path_stamp)
                        except (OSError, ValueError):
                            changed = True
                        if changed:
                            session.status[target.entry_id] = "uncertain"
                            session.uncertain.append(target.path)
                        else:
                            session.status[target.entry_id] = "cancelled"
                yield session
            except (ValueError, OSError, KeyError, IndexError, TypeError) as exc:
                logging.exception("批次快照不可用，保留原文件")
                self.problems.append(f"{feature} 快照读取失败，已保留原件。{exc}")
