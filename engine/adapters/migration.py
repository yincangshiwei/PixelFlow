"""显式导入旧版预设。不移动源目录，不复用旧模型或上次的覆盖设置。"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .state import atomic_json


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _fingerprint(state):
    return _hash(json.dumps(state,ensure_ascii=False,sort_keys=True).encode("utf-8"))


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


class Migration:
    def __init__(self, data, libraries):
        self.base = data.resolve()/"migration"
        self.libraries = libraries
        self.index = self.base/"latest.json"
        if self.index.exists():
            info = _read(self.index)
            if info["status"] == "applying":
                self._restore(info, interrupted=True)

    def latest(self):
        return _read(self.index) if self.index.is_file() else None

    def _folder(self, key):
        if len(key) != 32 or any(c not in "0123456789abcdef" for c in key):
            raise ValueError("迁移记录编号无效")
        folder = self.base/key
        if folder.resolve() != folder:
            raise ValueError("迁移目录已重定向")
        return folder

    def _record(self, info, status):
        info["status"] = status
        atomic_json(self._folder(info["migration_id"])/"report.json", info)
        atomic_json(self.index, info)
        return info

    def _restore(self, info, interrupted=False):
        folder = self._folder(info["migration_id"])
        changes = _read(folder/"changes.json")
        states = {}
        for feature, after in changes.items():
            before = _read(folder/"before"/(feature+".json"))
            current = self.libraries[feature]._read()
            if _fingerprint(current) != after and before != current:
                raise ValueError("迁移后预设库已有变更，请先导出新内容并核对备份")
            states[feature] = before
        # 万一回滚中途断电，下一次启动仍能检查已写入的每个库。
        self._record(info,"applying")
        for feature, state in states.items():
            self.libraries[feature]._write(state)
        return self._record(info, "interrupted" if interrupted else "rolled_back")

    def undo(self, migration_id):
        info = self.latest()
        if not info or info["migration_id"] != migration_id or info["status"] != "completed":
            raise ValueError("找不到可回退的本次迁移")
        return self._restore(info)

    @staticmethod
    def _sources(root):
        source = root/"presets"
        if not root.is_absolute() or not source.is_dir() or source.resolve() != source:
            raise ValueError("请选择包含 presets 子目录的旧版数据根目录")
        paths = []
        for directory in sorted(source.iterdir()):
            if directory.is_dir() and directory.resolve() == directory:
                paths.extend(sorted(directory.glob("*.json")))
        state = root/"runtime/preset_state.json"
        if state.exists():
            paths.append(state)
        if not paths:
            raise ValueError("旧版目录未找到可导入的预设")
        if len(paths) > 2000:
            raise ValueError("旧版预设超过 2000 项，请分批导入")
        return paths

    def import_legacy(self, root):
        root = Path(root)
        if root.resolve() == self.base.parent:
            raise ValueError("请选择旧版数据目录")
        paths = self._sources(root)
        key = uuid4().hex
        folder = self._folder(key)
        folder.mkdir(parents=True)
        notes = []
        report = {"migration_id":key,"root":str(root),"time":datetime.now(timezone.utc).isoformat(),
                  "backup":str(folder),"entries":notes}
        saved = []
        total = 0
        for path in paths:
            relative = path.relative_to(root)
            note = {"file":str(relative),"feature_id":path.parent.name,"name":path.stem,
                    "reason":"","status":"saved"}
            notes.append(note)
            if not path.is_file() or path.resolve() != path or path.stat().st_size > 3*1024*1024:
                note.update(status="failed",reason="文件过大或路径被重定向，已跳过并保留原件")
                continue
            raw = path.read_bytes()
            total += len(raw)
            if total > 128*1024*1024:
                raise ValueError("备份总量超出限制，原预设未改变")
            dest = folder/"original"/relative
            dest.parent.mkdir(parents=True,exist_ok=True)
            dest.write_bytes(raw)
            note["sha256"] = _hash(raw)
            if _hash(dest.read_bytes()) != note["sha256"]:
                raise OSError("校验旧版备份失败")
            saved.append((dest,note))
        before = {f:lib._read() for f,lib in self.libraries.items()}
        after = {}
        selected = {}
        for path,note in saved:
            feature = note["feature_id"]
            try:
                data = _read(path)
                if not isinstance(data,dict):
                    raise ValueError("JSON 根节点必须为对象")
                if feature == "runtime" and path.name == "preset_state.json":
                    selected = data
                    continue
                if feature not in self.libraries:
                    note.update(status="skipped",reason="旧功能未注册，仅备份")
                    continue
                lib = self.libraries[feature]
                options = lib.validate(data,legacy=True)["options"]
                if feature == "transparent_image" and options.get("keep_matting"):
                    note["reason"] = "请在输出设置中重新确认透明副本"
                    options["keep_matting"] = False
                name = lib.check_name("旧版默认" if path.stem == "default" else path.stem)
                state = after.setdefault(feature,{**before[feature],"presets":before[feature]["presets"].copy()})
                if name in state["presets"]:
                    note.update(status="skipped",reason="新版已有同名预设，保留现有内容")
                    continue
                state["presets"][name] = options
                note.update(status="imported",name=name)
            except (ValueError,TypeError,KeyError,RecursionError,OverflowError) as exc:
                note.update(status="failed",reason=str(exc)[:400])
        changes = {}
        for feature,state in after.items():
            if state == before[feature]:
                continue
            if not before[feature]["presets"]:
                name = selected.get(feature)
                if name == "default":
                    name = "旧版默认"
                if isinstance(name,str) and name in state["presets"]:
                    state["selected"] = name
            atomic_json(folder/"before"/(feature+".json"),before[feature])
            changes[feature] = _fingerprint(state)
        atomic_json(folder/"changes.json",changes)
        self._record(report,"applying")
        try:
            for feature in changes:
                self.libraries[feature]._write(after[feature])
            return self._record(report,"completed")
        except Exception:
            self._restore(report,interrupted=True)
            raise
