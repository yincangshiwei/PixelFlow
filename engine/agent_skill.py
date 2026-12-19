"""在固定位置只读核对 PixelFlow Skill，不加载 YAML 标签或正文。"""
import os
import re
import stat
from pathlib import Path

SKILL_VERSION = "1.1.0"
HEADER_LIMIT = 8192
VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


def local(path):
    return path.is_absolute() and not str(path).startswith(("//", "\\\\"))


def locations(skill_file):
    if skill_file:
        yield "custom", skill_file
        return
    try:
        home = Path.home()
    except RuntimeError:
        home = None
    for client, var in (("codex", "CODEX_HOME"), ("claude", "CLAUDE_CONFIG_DIR"), ("agents", None)):
        override = os.environ.get(var) if var else None
        if not override and not home:
            continue
        base = Path(override) if override else home / ("." + client)
        if local(base):
            yield client, base / "skills" / "pixelflow" / "SKILL.md"


def read_version(stream):
    # 仅识别发行版使用的 metadata.version 块形式。缺失、歧义、前言过长均交给用户核对。
    first = stream.readline(16)
    if first.decode("utf-8-sig").rstrip() != "---":
        return None
    remaining = HEADER_LIMIT - len(first)
    name, version = None, None
    metadata = in_metadata = False
    indent = None
    while remaining:
        raw = stream.readline(remaining + 1)
        if not raw or len(raw) > remaining:
            return None
        remaining -= len(raw)
        line = raw.decode("utf-8").partition(" #")[0].rstrip()
        if not line or line.lstrip().startswith("#"):
            continue
        if line == "---":
            return version if name == "pixelflow" else None
        key, colon, value = line.partition(":")
        value = value.strip()
        if len(value) >= 2 and value[0] in "\"'" and value[-1] == value[0]:
            value = value[1:-1]
        if not line[0].isspace():
            in_metadata = key == "metadata"
            if in_metadata:
                if metadata or value or not colon:
                    return None
                metadata = True
            elif key == "name":
                if name is not None:
                    return None
                name = value
        elif in_metadata:
            depth = len(line) - len(line.lstrip(" "))
            if indent is None:
                indent = depth
            if depth == indent and key.strip() == "version":
                if version is not None or not VERSION.fullmatch(value):
                    return None
                version = value
    return None


def check(skill_file=None, target=None):
    if not isinstance(target, str) or not VERSION.fullmatch(target):
        target = SKILL_VERSION
    installed, warnings = [], []
    for client, path in locations(skill_file):
        version = None
        try:
            if stat.S_ISREG(path.stat().st_mode):
                with path.open("rb") as stream:
                    version = read_version(stream)
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            pass  # 不将异常信息、文件路径或文件文本带给 Agent。
        if version is None:
            status = "unknown"
            warnings.append(f"{client} 版本未知，请先核对本地修改，勿直接覆盖。")
        elif version == target:
            status = "current"
        elif tuple(map(int, version.split("."))) < tuple(map(int, target.split("."))):
            status = "outdated"
            warnings.append(f"{client} {version} 已过期，请按桌面设置中的指令备份后更新，保留用户修改。")
        else:
            status = "newer"
            warnings.append(f"{client} {version} 版本较新，请勿降级，调用前核对接口兼容性。")
        installed.append({"client": client, "version": version, "status": status})
    states = {entry["status"] for entry in installed}
    status = next((s for s in ("outdated", "unknown", "newer", "current") if s in states), "missing")
    result = {"status": status, "installed": installed}
    if warnings:
        result["message"] = f"PixelFlow Skill 可用版本 {target}。" + "".join(warnings)
    return {"skill_version": target, "skill_check": result}
