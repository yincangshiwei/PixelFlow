"""小型本地状态的持久化与文件版本标识。"""
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .output_files import file_stamp
from .paths import resolved_path


def atomic_json(path: Path, state) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(mode="w", dir=path.parent, delete=False, encoding="utf-8")
    try:
        with tmp:
            json.dump(state, tmp, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def version(stamp) -> str:
    # 永不把文件 ID 和纳秒时间戳作为 JS Number 暴露。
    return hashlib.sha256(repr(tuple(stamp)).encode()).hexdigest()[:32] if stamp else ""


def current_version(path: str | Path) -> str:
    path = Path(path)
    if resolved_path(path) != path:
        raise ValueError(f"文件位置已重定向 {path}")
    return version(file_stamp(path))
