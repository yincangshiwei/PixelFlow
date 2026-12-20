"""已登记原图的磁盘操作。主进程提供确认及回收站，移动和复制从不替换现有文件。"""
from __future__ import annotations

from dataclasses import replace
import errno
import hashlib
import os
from pathlib import Path, PureWindowsPath
import tempfile

from core.diagnostics import describe_error
from .output_files import check_folder, is_readonly, require_writable_file
from .paths import io_path, resolved_path
from .state import current_version


def component(value: str) -> str:
    if (not isinstance(value, str) or not value.strip() or not value.isprintable()
            or value.endswith((" ", ".")) or any(c in value for c in '/\\:*?"<>|')
            or len(value.encode("utf-16-le")) > 510
            or (os.path.isreserved(value) if hasattr(os.path, "isreserved") and os.name == "nt"
                else PureWindowsPath(value).is_reserved())):
        raise ValueError("名称为空、过长、使用系统保留名或包含无效字符")
    return value


def named_sources(sources, names):
    if not names:
        return sources
    if names.keys() - {s.entry_id for s in sources}:
        raise ValueError("指定输出名的图片不在处理范围内")
    return [replace(s, output_name=component(names[s.entry_id])) if s.entry_id in names else s for s in sources]


def _directory(path: Path):
    if not path.is_absolute() or ".." in path.parts or resolved_path(path, strict=True) != path:
        raise ValueError(f"目录不可用或已重定向 {path}")
    if not io_path(path).is_dir():
        raise ValueError(f"不是文件夹 {path}")


def create_folder(parent: str, name: str):
    root = Path(parent)
    _directory(root)
    folder = root / component(name)
    check_folder(folder, root)
    io_path(folder).mkdir()
    return {"path": str(folder)}


def _verify(path, expected):
    if not expected or current_version(path) != expected:
        raise ValueError(f"文件已变化，请刷新原图后重试 {path}")


def _exclusive_move(source, destination):
    # Windows 的 rename 不会替换同名文件。POSIX 用排他链接，禁止并发覆盖。
    if os.name == "nt":
        os.rename(io_path(source), io_path(destination))
        return
    os.link(source, destination)
    try:
        source.unlink()
    except OSError:
        if source.samefile(destination):
            destination.unlink()
        raise


def copy_verified(source, destination, expected, check=None):
    """独占提交前回读临时文件，防止跨卷移动出错后删除仅存的原图。"""
    digest = hashlib.sha256()
    pending = None
    try:
        with io_path(source).open("rb") as src, tempfile.NamedTemporaryFile(
            dir=io_path(destination.parent), prefix=".pixelflow-", delete=False
        ) as tmp:
            pending = Path(tmp.name)
            while chunk := src.read(1024 * 1024):
                if check:
                    check()
                digest.update(chunk)
                tmp.write(chunk)
            tmp.flush()
            os.fsync(tmp.fileno())
        with pending.open("rb") as copy:
            actual = hashlib.sha256()
            while chunk := copy.read(1024 * 1024):
                if check:
                    check()
                actual.update(chunk)
        if digest.digest() != actual.digest():
            raise OSError("复制结果核对失败，已保留原图")
        _verify(source, expected)
        _directory(destination.parent)
        if check:
            check()
        _exclusive_move(pending, destination)
        pending = None
        return current_version(destination)
    finally:
        if pending and resolved_path(destination.parent) == destination.parent:
            pending.unlink(missing_ok=True)


def manage(materials, *, entry_id, source_version, path, action,
           destination=None, auto_number=False, pending_source=None, check=None):
    source, = materials.select([entry_id])
    original = Path(source.path)
    if source.path != path or source.source_version != source_version:
        raise ValueError("素材路径或版本已变化，请刷新后重试")
    _verify(original, source_version)
    cache = (materials.is_temporary(entry_id) or original.is_relative_to(materials.extractor.cache)
             or original.is_relative_to(materials.extractor.clipboard))
    if action == "properties":
        stat = io_path(original).stat()
        return {"path": path, "source_version": source_version, "size": stat.st_size,
                "mtime": stat.st_mtime, "readonly": is_readonly(original), "temporary": cache}
    if action != "copy":
        if cache:
            raise ValueError("临时素材仅可复制、另存或移出列表")
        if pending_source and pending_source(original):
            raise ValueError("未完成的批次仍需使用原图，请先续跑或改用复制")
        require_writable_file(original, replace=False)
    if action == "trash":
        # 只返回已核对的路径。宿主调用操作系统回收站，失败不得降级为直接删除。
        return {"path": path, "source_version": source_version}
    if action not in ("rename", "move", "copy") or not destination:
        raise ValueError("请选择文件操作和目标位置")
    target = Path(destination)
    _directory(target.parent)
    component(target.name)
    if target.suffix != original.suffix or action == "rename" and target.parent != original.parent:
        raise ValueError("请保留源文件扩展名，改名时不能更换目录")
    check_folder(target.parent, target.parent)
    if target == original and action != "copy":
        raise ValueError("目标与原文件相同，请更换名称或目录")
    candidate = target
    number = 0
    while materials.contains_path(candidate) or io_path(candidate).exists() or io_path(candidate).is_symlink():
        if not auto_number:
            raise FileExistsError(f"目标已存在，未覆盖 {candidate}")
        number += 1
        candidate = target.with_name(component(f"{target.stem}_{number}{target.suffix}"))
    _verify(original, source_version)
    if action == "copy":
        return {"path": str(candidate), "source_version": copy_verified(original, candidate, source_version, check)}
    if check:
        check()
    try:
        _exclusive_move(original, candidate)
        version = source_version
    except OSError as exc:
        if exc.errno != errno.EXDEV and getattr(exc, "winerror", None) != 17:
            raise
        version = copy_verified(original, candidate, source_version, check)
        try:
            _verify(original, source_version)
            _verify(candidate, version)
            require_writable_file(original, replace=False)
            io_path(original).unlink()
        except (OSError, ValueError) as failure:
            return {"path": str(candidate), "source_version": version,
                    "warning": f"已复制，未删除原件。\n{describe_error(failure)}"}
    return materials.relocate(source, candidate, version)
