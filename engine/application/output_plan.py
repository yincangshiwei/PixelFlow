"""一次为有序输入预留所有逐图目标。只读规划，续跑直接复用原目标。"""
from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from engine.adapters.output_files import (
    absolute_path, check_folder, file_stamp, image_format, path_key, require_writable_file,
)
from engine.adapters.state import version
from engine.features.basic import checked_boxes, size_count, size_suffix
from engine.domain.output import (
    FileStamp, OutputPolicy, OutputSource, OutputTarget, Reservations, build_stem,
)

__all__ = [
    "FileStamp", "OutputPolicy", "OutputSource", "OutputTarget",
    "build_stem", "file_stamp", "plan_outputs",
]


@dataclass(frozen=True)
class _Prepared:
    entry_id: str
    order: int
    source: Path
    root: Path
    folder: Path
    source_stamp: FileStamp | None
    output_name: str


def _prepare(sources: Iterable[OutputSource], policy: OutputPolicy,
             key: Callable[[Path], str]) -> tuple[list[_Prepared], Reservations]:
    common = None if policy.at_source else absolute_path(policy.root_dir)
    entries: list[_Prepared] = []
    ids: set[str] = set()
    orders: set[int] = set()
    inputs: set[str] = set()
    folders: set[str] = set()
    checked: set[tuple[Path, Path]] = set()
    for index, item in enumerate(sources, start=1):
        order = index if item.order is None else item.order
        if type(order) is not int or order < 1 or order in orders:
            raise ValueError("原始序号必须为不重复的正整数")
        if not isinstance(item.entry_id, str) or not item.entry_id or item.entry_id in ids:
            raise ValueError("素材 ID 必须是非空且不重复的字符串")
        source = absolute_path(item.path)
        if key(source) in inputs:
            raise ValueError(f"输入路径重复 {source}")
        if policy.at_source and Path(item.path) != source:
            raise ValueError(f"原图模式不允许重定向的源路径 {item.path}")
        root = common or source.parent
        folder = policy.folder(root, item.relative_path)
        if (root, folder) not in checked:
            check_folder(folder, root)
            checked.add((root, folder))
            # 某项的文件名也可能是另一项的相对目录。
            folders.update(key(p) for p in (folder, *folder.parents))
        stamp = file_stamp(source)
        if item.source_version and (source != Path(item.path) or version(stamp) != item.source_version):
            raise ValueError(f"原图已修改，请刷新并核对后再处理 {item.path}")
        entries.append(_Prepared(item.entry_id, order, source, root, folder, stamp, item.output_name))
        ids.add(item.entry_id)
        orders.add(order)
        inputs.add(key(source))
    if not entries:
        raise ValueError("请先添加素材")
    return entries, Reservations(inputs, folders, key, file_stamp)


def plan_outputs(
    sources: Iterable[OutputSource], policy: OutputPolicy, options: Mapping, *,
    key: Callable[[Path], str] = path_key,
    crop_overrides=None,
) -> tuple[OutputTarget, ...]:
    """按原始序号分配冲突后缀，按传入顺序返回计划。覆盖授权由提交方复查。"""
    entries, reserved = _prepare(sources, policy, key)
    requested = options.get("_output_format", options.get("output_format", "")) or ""
    keep_extra = options.get("enable_matting") and options.get("keep_matting")
    count = size_count(options)
    if count > 1 and policy.mode == "overwrite":
        raise ValueError("多规格输出不能覆盖原图，请选择另存位置")
    boxes = checked_boxes(crop_overrides, entries) if crop_overrides is not None else {}
    targets = {}
    variants = ((e, i) for e in sorted(entries, key=lambda e: e.order) for i in range(count))
    for entry, i in variants:
        source = entry.source
        fmt, raw = image_format(requested, source)
        notes = [f"RAW 转换为 {fmt.upper()}"] if raw else []
        if entry.source_stamp is None:
            notes.append("源文件不存在，执行前需重新导入")
        own = key(source) if policy.mode == "overwrite" else None
        stem = (entry.output_name or build_stem(source.stem, options, entry.order)) + size_suffix(options, i)
        if entry.output_name:
            notes.append("已单独指定输出名")
        # 同格式写回保留源文件的大小写及 JPEG、TIF 别名。
        ext = fmt
        suffix = source.suffix.lstrip(".")
        if own and not raw and suffix.lower() in (fmt, {"jpg": "jpeg", "tiff": "tif"}.get(fmt)):
            ext = suffix
        main, stamp, renamed = reserved.allocate(
            entry.folder, stem, ext, overwrite=policy.overwrite, own_source=own,
        )
        if renamed:
            notes.append("主图自动避让")
        if stamp is not None:
            require_writable_file(main)
        if key(main) == own:
            notes.append("写回源图")
        elif stamp is not None:
            notes.append("覆盖已有文件")
        extra = extra_stamp = None
        if keep_extra:
            extra, extra_stamp, renamed = reserved.allocate(
                entry.folder, f"{main.stem}_matted", "png", overwrite=policy.overwrite,
            )
            if renamed:
                notes.append("透明副本自动避让")
            if extra_stamp is not None:
                require_writable_file(extra)
                notes.append("覆盖已有透明副本")
        targets[entry.entry_id, i] = OutputTarget(
            entry_id=uuid4().hex if count > 1 else entry.entry_id,
            source_id=entry.entry_id if count > 1 else "", size_index=i,
            crop_box=boxes.get(entry.entry_id, ()),
            source=str(source), order=(entry.order - 1) * count + i + 1,
            path=str(main), extra=str(extra) if extra else None, format=fmt,
            overwrite=policy.overwrite, warnings=tuple(notes), root=str(entry.root),
            source_stamp=entry.source_stamp, path_stamp=stamp, extra_stamp=extra_stamp,
        )
    return tuple(targets[entry.entry_id, i] for entry in entries for i in range(count))
