"""文件工具预设只规范化表单值。目录、授权、操作范围和分析结果均在实际任务中确定。"""
from functools import partial

from engine.features.dedupe import normalize_dedupe
from engine.features.inspection import normalize_preset
from engine.features.organize import normalize_archive, normalize_rename


# 固定标识也是本机预设子目录名。不能将请求中的任意 feature_id 用作路径。
_RULES = {
    "check": partial(normalize_preset, "check"),
    "info": partial(normalize_preset, "info"),
    "archive": normalize_archive,
    "rename": normalize_rename,
    "dedupe": normalize_dedupe,
}
FILE_PRESETS = frozenset(_RULES)


def normalize(tool: str, options: dict, *, legacy: bool = False) -> dict:
    # Presets.validate 已在导入旧 JSON 时核对 _schema_version。没有旧版文件工具参数迁移。
    if tool not in _RULES or not isinstance(options, dict) or "destination" in options or "in_place" in options:
        raise ValueError("请求含未声明的参数")
    return _RULES[tool](options)
