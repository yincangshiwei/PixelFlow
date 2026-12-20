"""逐图输出策略、命名及预留。磁盘状态由调用方提供。"""
from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

FileStamp = tuple[int, int, int, int]


class NonFilePath(ValueError):
    """目录、链接或设备占用了文件名，另存时可避让，不能直接覆盖。"""


@dataclass(frozen=True)
class OutputSource:
    entry_id: str
    path: str
    relative_path: str | None = None  # 包含文件名
    order: int | None = None          # 原批次序号，从 1 开始
    source_version: str = ""         # 工作区明确导入或刷新过的版本
    output_name: str = ""            # 仅本次计划，单独指定的无后缀名称


@dataclass(frozen=True)
class OutputPolicy:
    mode: str
    root_dir: str = ""
    auto_subfolder: bool = True
    keep_structure: bool = True
    file_overwrite: bool = False

    def __post_init__(self):
        if self.mode not in ("desktop", "custom", "copy", "overwrite"):
            raise ValueError("输出模式无效")
        if not all(isinstance(flag, bool) for flag in (
            self.auto_subfolder, self.keep_structure, self.file_overwrite,
        )):
            raise ValueError("输出策略开关必须是布尔值")

    @property
    def at_source(self) -> bool:
        return self.mode in ("copy", "overwrite")

    @property
    def overwrite(self) -> bool:
        return self.mode == "overwrite" if self.at_source else self.file_overwrite

    def folder(self, root: Path, relative_path: str | None) -> Path:
        if self.at_source:
            return root
        folder = root / "PixelFlow_output" if self.auto_subfolder else root
        if self.keep_structure and relative_path:
            # 同时防止盘符、UNC、跨平台分隔符及 Windows 尾部空格别名。
            parts = relative_path.replace("\\", "/").split("/")
            for part in parts:
                _check_component(part)
            folder = folder.joinpath(*parts[:-1])
        return folder


@dataclass(frozen=True)
class DocumentInput:
    entry_id: str
    path: str
    stamp: FileStamp | None
    label: str


@dataclass(frozen=True)
class OutputTarget:
    entry_id: str
    source: str
    order: int
    path: str
    extra: str | None
    format: str
    overwrite: bool
    warnings: tuple[str, ...]
    root: str
    source_stamp: FileStamp | None
    path_stamp: FileStamp | None
    extra_stamp: FileStamp | None
    members: tuple[DocumentInput, ...] = ()
    size_index: int = 0
    source_id: str = ""
    crop_box: tuple[int, ...] = ()


def _check_component(name: str) -> None:
    if (not name or name.endswith((" ", "."))
            or any(c in '/\\:*?"<>|' or ord(c) < 32 for c in name)):
        raise ValueError(f"无效的路径分量 {name!r}")


def build_stem(original_stem: str, options: Mapping, index: int) -> str:
    """启用重命名时按起始序号和位数补零，前缀非空时用下划线连接序号。"""
    if not options.get("enable_rename"):
        return original_stem
    digits = options.get("digits", 3)
    start = options.get("start_index", 1)
    if type(digits) is not int or not 1 <= digits <= 12 or type(start) is not int or start < 0:
        raise ValueError("重命名位数或起始序号无效")
    seq = str(start + index - 1).zfill(digits)
    prefix = (original_stem if options.get("prefix_mode") == "keep"
              else options.get("prefix", "").strip())
    return f"{prefix}_{seq}" if prefix else seq


class Reservations:
    """主图与透明副本共享命名空间。覆盖只放行当前项自己的源图。"""

    def __init__(self, sources: set[str], folders: set[str],
                 key: Callable[[Path], str], stamp: Callable[[Path], FileStamp | None]):
        self._sources = sources
        self._reserved = folders.copy()
        self._key = key
        self._stamp = stamp
        self._next: dict[str, int] = {}

    def allocate(self, folder: Path, stem: str, ext: str, *, overwrite: bool,
                 own_source: str | None = None) -> tuple[Path, FileStamp | None, bool]:
        name = f"{stem}.{ext}"
        _check_component(name)
        base = self._key(folder / name)
        number = 0 if overwrite else self._next.get(base, 0)
        while True:
            target = folder / (f"{stem}_{number}.{ext}" if number else name)
            key = self._key(target)
            protected = key in self._sources and key != own_source
            if key not in self._reserved and not protected:
                try:
                    version = self._stamp(target)
                except NonFilePath:
                    if overwrite:
                        raise
                    number += 1
                    continue
                if version is None or overwrite:
                    self._reserved.add(key)
                    self._next[base] = number + 1
                    return target, version, number > 0
            if overwrite:
                raise ValueError(f"目标冲突，不能覆盖其他输入、目录或本批输出 {target}")
            number += 1
