"""冻结批次与逐项状态。续跑未完成和重试失败使用不同集合。"""
from dataclasses import dataclass, field
from uuid import uuid4

from .output import OutputPolicy, OutputTarget


@dataclass(frozen=True)
class Plan:
    feature_id: str
    targets: tuple[OutputTarget, ...]
    options: dict
    policy: OutputPolicy
    plan_id: str = field(default_factory=lambda: uuid4().hex)

    resources: dict[str, str] = field(default_factory=dict)

    runtime: dict = field(default_factory=dict)

    def describe(self):
        return {
            "plan_id": self.plan_id, "confirm_required": self.policy.overwrite,
            "targets": [
                {"entry_id": t.entry_id, "source": t.source, "order": t.order,
                 **({"inputs": [t.source_id], "sources": [t.source]} if t.source_id else {}),
                 **({"inputs": [m.entry_id for m in t.members],
                     "sources": [m.label for m in t.members]} if t.members else {}),
                 "path": t.path, "extra": t.extra, "format": t.format,
                 "overwrite": t.overwrite, "warnings": list(t.warnings)}
                for t in self.targets
            ],
        }


@dataclass
class Session:
    plan: Plan
    session_id: str = field(default_factory=lambda: uuid4().hex)
    latest_job: str = ""
    jobs: list[str] = field(default_factory=list)
    interrupted: bool = False
    uncertain: list[str] = field(default_factory=list)
    status: dict[str, str] = field(init=False)

    def __post_init__(self):
        self.status = {t.entry_id: "pending" for t in self.plan.targets}

    @property
    def unfinished(self) -> bool:
        return any(value != "success" for value in self.status.values())

    def remaining(self, mode: str):
        allowed = {"resume": {"pending", "cancelled"}, "retry": {"failed"}}[mode]
        return tuple(t for t in self.plan.targets if self.status[t.entry_id] in allowed)

    def counts(self, targets):
        values = [self.status[t.entry_id] for t in targets]
        ok, failed = values.count("success"), values.count("failed")
        return {"total": len(values), "success": ok, "failed": failed,
                "unfinished": len(values) - ok - failed}
