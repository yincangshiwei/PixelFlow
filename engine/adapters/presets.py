"""每个功能用单一版本文件原子更新内容与选中项，名称不参与路径拼接。"""
import json
import os
import tempfile
from pathlib import Path
from typing import Callable

from engine.features.transparent import restore_matting_options


class Presets:
    def __init__(self, data_dir: Path, feature_id: str, normalize: Callable):
        self.path = data_dir / "presets" / feature_id / "library.json"
        self.feature_id = feature_id
        self.normalize = normalize

    def _read(self):
        if not self.path.exists():
            return {"schema_version": 1, "feature_id": self.feature_id,
                    "selected": "default", "presets": {}}
        state = json.loads(self.path.read_text(encoding="utf-8"))
        if (not isinstance(state, dict) or state.get("schema_version") != 1
                or state.get("feature_id") != self.feature_id
                or not isinstance(state.get("presets"), dict)
                or not isinstance(state.get("selected"), str)
                or not all(isinstance(x, dict) for x in state["presets"].values())):
            raise ValueError("预设库版本或内容异常，已保留原件")
        return state

    def _write(self, state):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(
            mode="w", dir=self.path.parent, delete=False, encoding="utf-8",
        )
        try:
            with tmp:
                json.dump(state, tmp, ensure_ascii=False, indent=2, allow_nan=False)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, self.path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def list(self) -> dict:
        state = self._read()
        return {"names": ["default", *sorted(state["presets"])],
                "selected": state["selected"]}

    def validate(self, options, legacy=False):
        data = options.copy()
        if legacy and "_schema_version" in data:
            version = data.pop("_schema_version")
            if type(version) is not int or version != 1:
                raise ValueError("无法迁移 _schema_version，请确认旧版预设版本")
        # preset.validate 用于导入，包括同为 v1、尚无智能增强字段的桌面导出文件。
        return {"options": self.normalize(restore_matting_options(self.feature_id, data), legacy=legacy)}

    def peek(self, name: str):
        return self.load(name, select=False)

    def load(self, name: str, *, select=True) -> dict:
        state = self._read()
        if name == "default":
            data = {}
        elif name in state["presets"]:
            data = restore_matting_options(self.feature_id, state["presets"][name])
        else:
            raise ValueError("预设不存在")
        options = self.normalize(data)
        if select and state["selected"] != name:
            state["selected"] = name
            self._write(state)
        return {"name": name, "options": options}

    @staticmethod
    def check_name(name):
        name = name.strip()
        if not name or name.casefold() == "default" or len(name) > 128:
            raise ValueError("预设名需为 1–128 字符，default 为保留名称")
        if not name.isprintable():
            raise ValueError("预设名称含控制字符")
        return name

    def rename(self, name, new_name):
        new_name = self.check_name(new_name)
        state = self._read()
        profiles = state["presets"]
        if name == "default" or name not in profiles or new_name in profiles:
            raise ValueError("预设不存在或与已有预设重名")
        profiles[new_name] = profiles.pop(name)
        if state["selected"] == name:
            state["selected"] = new_name
        self._write(state)
        return {"selected":state["selected"]}

    def save(self, name: str, options: dict, overwrite=False, legacy=False) -> dict:
        name = self.check_name(name)
        state = self._read()
        if name in state["presets"] and not overwrite:
            raise ValueError("已有同名预设，请确认覆盖或使用新名称")
        # 新保存的参数使用当前默认值。导入文件在存入前已补齐历史字段。
        normalized = self.validate(options, legacy=True)["options"] if legacy else self.normalize(options.copy())
        state["presets"][name] = normalized
        state["selected"] = name
        self._write(state)
        return {"name": name, "options": normalized}

    def delete(self, name: str) -> dict:
        state = self._read()
        if name == "default" or name not in state["presets"]:
            raise ValueError("默认预设或不存在的预设不可删除")
        del state["presets"][name]
        if state["selected"] == name:
            state["selected"] = "default"
        self._write(state)
        return {"selected": state["selected"]}
