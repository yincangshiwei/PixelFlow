"""按原始路径排序和分组。输出计划只为每份文档预留一次目标名。"""
import math
import re
from dataclasses import dataclass
from functools import cmp_to_key
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from core.processors.img2doc_processor import (
    default_img2doc_options, _directory_sort_key, _excel_sort_key, _natural_parts, _col2idx, _filename_compare,
)
from engine.adapters.excel import lookup
from engine.adapters.output_files import file_stamp, path_key
from engine.adapters.pages import source_size, uniform_ratio
from engine.adapters.paths import resolved_path
from engine.adapters.preview_changes import DirectoryChanges
from engine.application.output_plan import _prepare
from engine.domain.output import DocumentInput, OutputTarget
from .layers import normalize_layers

CHOICES = {
    "format": ("PPTX", "DOCX", "PDF"), "row_align": ("left", "center", "right"),
    "sort_mode": ("default", "folder_filename", "excel_sort"),
    "compress_format": ("JPEG", "WEBP"),
    "uniform_ratio_mode": ("auto", "custom", "1:1", "4:3", "3:4", "16:9", "9:16"),
    "uniform_fill_mode": ("auto", "solid", "blur", "transparent"),
}
LIMITS = {
    "width_cm": (1, 200), "height_cm": (1, 200), "count_per_page": (1, 100), "max_cols": (1, 20),
    "start_row": (1, 100000), "compress_target_kb": (1, 102400),
    "uniform_ratio_w": (1, 10000), "uniform_ratio_h": (1, 10000),
}


def normalize_document(raw, legacy=False):
    options = default_img2doc_options()
    for key, value in raw.items():
        if key not in options:
            raise ValueError(f"未知排版参数 {key}")
        if key in LIMITS:
            lo, hi = LIMITS[key]
            types = (int, float) if key in ("width_cm", "height_cm") else (int,)
            if type(value) not in types or not math.isfinite(value) or not lo <= value <= hi:
                raise ValueError(f"{key} 应在 {lo}–{hi} 之间")
        elif type(value) is not type(options[key]):
            raise ValueError(f"排版参数 {key} 类型不匹配")
        if key in CHOICES and value not in CHOICES[key]:
            raise ValueError(f"排版选项 {key} 不支持 {value}")
        options[key] = value
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", options["uniform_fill_color"]):
        raise ValueError("填充颜色格式无效")
    options["overlay_layers"] = normalize_layers(raw, page=True, legacy=legacy)
    options.pop("custom_fonts")
    if legacy:
        for layer in options["overlay_layers"]:
            if layer["source"] == "excel" and not layer["excelFile"]:
                layer["excelFile"] = options["excel_path"]
    return options


def sorted_groups(sources, options):
    if not sources:
        raise ValueError("排版需要至少一张图片")
    mode = options["sort_mode"]
    mapping = None
    if mode == "excel_sort":
        cols = [options[key].strip().upper() for key in ("col_name", "col_val")]
        if any(not re.fullmatch("[A-Z]{1,3}", col) for col in cols):
            raise ValueError("Excel 排序请填写列字母")
        mapping = lookup(options["excel_path"], _col2idx(cols[0])+1, _col2idx(cols[1])+1,
                         options["start_row"], purpose="sort")

    filename_order = cmp_to_key(_filename_compare)

    def order(source):
        path = Path(source.path)
        if mapping is not None:
            value = mapping.get(path.stem, mapping.get(path.name))
            return _excel_sort_key(value), _natural_parts(path.name)
        name = filename_order(path.name)
        if mode == "folder_filename":
            return _directory_sort_key(path.parent), name
        return name

    ordered = sorted(sources, key=order)
    if not options["group_by_folder"]:
        return [ordered]
    groups = {}
    for source in ordered:
        groups.setdefault(Path(source.path).parent, []).append(source)
    return [groups[key] for key in sorted(groups, key=_directory_sort_key)]


@dataclass(frozen=True)
class PreviewPage:
    index: int
    members: tuple[DocumentInput, ...]
    ratio: float | None
    group_version: str

    def cache_key(self):
        return self.index, self.ratio, self.group_version, [(m.path, m.stamp) for m in self.members]


def _member(source):
    path = Path(source.path)
    if resolved_path(path) != path or not (stamp := file_stamp(path)):
        raise ValueError(f"排版素材已移动或删除 {path}")
    return DocumentInput(source.entry_id, source.path, stamp, source.path)


class PreviewPages:
    """按导入集合、勾选顺序和排序规则复用组页索引，仅在预览锁内使用。"""
    def __init__(self):
        self.key = None
        self.changes = None
        self.positions = {}
        self.sizes = {}
        self.ratios = {}

    def clear(self):
        if self.changes is not None:
            self.changes.close()
            self.changes = None
        self.key = None
        self.positions.clear()
        self.sizes.clear()
        self.ratios.clear()

    def _prepare(self, materials, ids, options, assets):
        auto = options["uniform_ratio_enabled"] and options["uniform_ratio_mode"] == "auto"
        sort = options["sort_mode"]
        table = ()
        if sort == "excel_sort":
            path = options["excel_path"]
            table = path, assets[path], options["col_name"], options["col_val"], options["start_row"]
        key = materials.collection_id, tuple(ids), sort, table, options["group_by_folder"], auto
        if key == self.key:
            return
        self.clear()
        sources = materials.select(ids)
        for group in sorted_groups(sources, options):
            for position, source in enumerate(group):
                self.positions[source.entry_id] = group, position
        if auto:
            self.changes = DirectoryChanges({Path(source.path).parent for source in sources})
        self.key = key

    def size(self, member):
        # 每条目仅保留最新版本的尺寸；切换集合时整体释放。
        cached = self.sizes.get(member.path)
        if not cached or cached[0] != member.stamp:
            cached = self.sizes[member.path] = (member.stamp, source_size(member.path))
        return cached[1]

    def _auto_ratio(self, group, members, options, cancelled):
        # 当前页即使命中也逐项复核。只有自动比例依赖其他页的尺寸。
        key = group[0].entry_id
        if self.changes.changed():
            self.ratios.clear()
        cached = self.ratios.get(key)
        if cached and all(cached[0].get(m.path) == m.stamp for m in members):
            return cached[1], cached[2]
        page = {m.path: m for m in members}
        whole = []
        for source in group:
            if cancelled():
                raise InterruptedError("已取消排版")
            whole.append(page.get(source.path) or _member(source))
        stamps = {m.path: m.stamp for m in whole}
        ratio = uniform_ratio(whole, options, size_of=self.size, cancelled=cancelled)
        tag = sha256(repr(stamps).encode()).hexdigest()
        self.ratios[key] = stamps, ratio, tag
        return ratio, tag

    def page(self, materials, ids, entry_id, options, assets, cancelled):
        self._prepare(materials, ids, options, assets)
        if entry_id not in self.positions:
            raise ValueError("此图片不在排版范围内")
        group, position = self.positions[entry_id]
        count = options["count_per_page"]
        index = position // count
        members = tuple(_member(s) for s in group[index*count:(index+1)*count])
        if self.changes is not None:
            ratio, tag = self._auto_ratio(group, members, options, cancelled)
        else:
            ratio, tag = uniform_ratio(members, options), ""
        return PreviewPage(index, members, ratio, tag)


def document_targets(sources, policy, options):
    if policy.at_source and not options["group_by_folder"] and len({Path(s.path).parent for s in sources}) > 1:
        raise ValueError("跨目录合并请选公共输出路径，或开启按目录分组")
    if not options["group_by_folder"]:
        from dataclasses import replace
        sources = [replace(s, relative_path=None) for s in sources]
    prepared, reserved = _prepare(sources, policy, path_key)
    by_id = {p.entry_id: p for p in prepared}
    results = []
    for i, group in enumerate(sorted_groups(sources, options), 1):
        first = by_id[group[0].entry_id]
        fmt = options["format"].lower()
        stem = first.source.parent.name if options["group_by_folder"] else "图片排版"
        path, before, renamed = reserved.allocate(first.folder, stem or "图片排版", fmt, overwrite=policy.overwrite)
        notes = [f"合并 {len(group)} 张，共 {math.ceil(len(group)/options['count_per_page'])} 页"]
        if renamed:
            notes.append("文档自动避让")
        if before:
            notes.append("覆盖已有文档")
        members = tuple(DocumentInput(s.entry_id, s.path, by_id[s.entry_id].source_stamp, s.path)
                        for s in group)
        results.append(OutputTarget(uuid4().hex, str(first.source), i, str(path), None, fmt,
                                    policy.overwrite, tuple(notes), str(first.root),
                                    first.source_stamp, before, None, members))
    return tuple(results)
