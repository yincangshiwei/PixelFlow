"""只在 Windows 文件系统调用处使用扩展路径。界面、清单和授权仍使用普通路径。"""
import os
from pathlib import Path

# 预留同目录临时文件名，避免在创建临时文件时才越过 Windows 路径长度限制。
_EXTEND_AT = 220


def plain_path(path: Path) -> Path:
    if os.name == "nt":
        value = str(path)
        if value[:8].upper() == "\\\\?\\UNC\\":
            return Path("\\\\" + value[8:])
        if value.startswith("\\\\?\\") and value[5:7] == ":\\":
            return Path(value[4:])
    return path


def io_path(path: Path | str, *, tree=False) -> Path:
    """扫描目录时子项长度未知。为同目录临时文件和非 BMP 字符也留出空间。"""
    path = Path(path)
    if os.name != "nt" or not path.is_absolute():
        return path
    value = str(path)
    if value.startswith(("\\\\?\\", "\\\\.\\")):
        return path
    if not tree and len(value.encode("utf-16-le", "surrogatepass")) < 2 * _EXTEND_AT:
        return path
    if ".." in path.parts or any(p.endswith((" ", ".")) or ":" in p for p in path.parts[1:]):
        raise ValueError(f"路径包含不能直接访问的目录或文件名 {path}")
    if value.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + value[2:])
    return Path("\\\\?\\" + value)


def resolved_path(path: Path, *, strict=False) -> Path:
    return plain_path(io_path(path).resolve(strict=strict))
