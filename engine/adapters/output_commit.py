"""逐文件提交。预留路径在运行和续跑期间都不得重新命名。"""
from __future__ import annotations

import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

from core.image_io import is_raw_path
from engine.adapters.output_files import check_folder, file_stamp, require_writable_file
from engine.adapters.paths import io_path, resolved_path
from engine.domain.output import OutputTarget


def check_source(item: OutputTarget) -> None:
    for member in item.members:
        path = Path(member.path)
        if not io_path(path).is_file() or resolved_path(path) != path or file_stamp(path) != member.stamp:
            raise FileNotFoundError(f"文档输入已移动或内容变化，整组停止写出 {member.label}")
    source = Path(item.source)
    if not io_path(source).is_file() or resolved_path(source) != source or file_stamp(source) != item.source_stamp:
        raise FileNotFoundError(f"源文件已移动或内容已变化，请重新规划：{source}")


def _check_target(item: OutputTarget, extra: bool, confirmed: bool) -> Path:
    if extra and not item.extra:
        raise ValueError("计划中没有透明副本")
    dest = Path(item.extra if extra else item.path)
    stamp = item.extra_stamp if extra else item.path_stamp
    root = Path(item.root)
    check_folder(dest.parent, root)
    if is_raw_path(dest) or (extra and dest in (Path(item.source), Path(item.path))):
        raise ValueError(f"禁止写入该目标：{dest}")
    if stamp is not None and not (item.overwrite and confirmed):
        raise PermissionError(f"需要确认覆盖：{dest}")
    # 主图按计划覆盖了原图后，副本使用同一次处理已保留的透明像素。
    if not extra or Path(item.source) != Path(item.path):
        check_source(item)
    if file_stamp(dest) != stamp:
        raise FileExistsError(f"目标文件已变化，请重新规划：{dest}")
    if stamp is not None:
        require_writable_file(dest)
    return dest


def commit_file(
    item: OutputTarget,
    encode: Callable[[Path], None],
    *,
    extra: bool = False,
    confirm_overwrite: bool = False,
    cancelled: Callable[[], bool] | None = None,
    before_commit: Callable[[], object] | None = None,
) -> str:
    """同目录编码后复核快照。无覆盖授权的提交须由文件系统保证排他创建。"""
    if cancelled and cancelled():
        raise InterruptedError("处理已取消")
    target = _check_target(item, extra, confirm_overwrite)
    dest = io_path(target)
    dest.parent.mkdir(parents=True, exist_ok=True)
    _check_target(item, extra, confirm_overwrite)
    with tempfile.NamedTemporaryFile(
        prefix=".pixelflow-", suffix=dest.suffix, dir=dest.parent, delete=False
    ) as temp:
        pending = Path(temp.name)
    moved = False
    try:
        encode(pending)
        if before_commit is not None:
            before_commit()
        if cancelled and cancelled():
            raise InterruptedError("写出已取消")
        if pending.is_symlink() or not pending.is_file() or not pending.stat().st_size:
            raise OSError("编码器未生成有效文件")
        stamp = item.extra_stamp if extra else item.path_stamp
        _check_target(item, extra, confirm_overwrite)
        if stamp is not None:
            os.replace(pending, dest)
            moved = True
        elif os.name == "nt":
            # Windows rename 在目标已存在时失败，也可用于不支持硬链接的卷。
            os.rename(pending, dest)
            moved = True
        else:
            # POSIX rename 会覆盖并发创建的目标。硬链接不支持时安全失败。
            os.link(pending, dest)
        return str(target)
    finally:
        if not moved:
            try:
                if pending.parent.resolve() == pending.parent:
                    pending.unlink(missing_ok=True)
            except OSError:
                # 不可将已成功发布的文件报告为失败，或掩盖原始的编码异常。
                logging.warning("临时文件清理失败 %s", pending, exc_info=True)
