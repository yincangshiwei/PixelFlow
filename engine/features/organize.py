"""按预览清单逐项复制或改名。所有主名均来自受限字段，撤销只接受已提交记录。"""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

from PIL import Image, ExifTags

from core.diagnostics import describe_error
from core.image_io import is_raw_path, load_image
from core.metadata_utils import capture_date
from engine.adapters.output_files import check_folder, file_stamp, path_key, require_writable_file
from engine.adapters.paths import io_path
from engine.adapters.source_files import component, manage
from engine.adapters.state import current_version
from engine.domain.output import NonFilePath, OutputPolicy, Reservations


_RENAME = {
    "template": "{name}_{n}", "position": 0, "delete": 0, "insert": "", "pattern": "", "replacement": "",
    "prefix_separator": "", "prefix_part": 1,
    "group": "all", "start": 1, "digits": 3, "excel_file": "", "match_column": 1, "data_column": 2,
    "excel_row_start": 2,
}
_FIELDS = re.compile(r"\{(name|original|folder|prefix|n|excel)\}")
_RULES = ("date", "format", "size", "orientation", "filename")


def _guard_repeats(nodes, repeated=False):
    # Python 3.12 的 re 无匹配超时。按解析树检查，避免将转义、字符集与普通分组误当嵌套量词。
    from re import _parser as rx
    for op, arg in nodes:
        if op in (rx.MAX_REPEAT, rx.MIN_REPEAT, rx.POSSESSIVE_REPEAT):
            low, high, body = arg
            if (repeated and low != high) or (high > 1 and body.getwidth()[0] == 0):
                raise ValueError("请简化正则中的嵌套重复或重复分支")
            _guard_repeats(body, repeated or high > 1)
        elif op in (rx.SUBPATTERN, rx.ASSERT, rx.ASSERT_NOT):
            _guard_repeats(arg[-1], repeated)
        elif op is rx.ATOMIC_GROUP:
            _guard_repeats(arg, repeated)
        elif op is rx.BRANCH:
            if repeated and any(branch.getwidth()[0] == 0 for branch in arg[1]):
                raise ValueError("请简化正则中的嵌套重复或重复分支")
            for branch in arg[1]:
                _guard_repeats(branch, repeated)
        elif op is rx.GROUPREF_EXISTS:
            for branch in arg[1:]:
                if branch:
                    _guard_repeats(branch, repeated)


def _regex(pattern, replacement=None):
    from re import _parser
    try:
        _guard_repeats(_parser.parse(pattern))
        compiled = re.compile(pattern)
        if replacement is not None:
            compiled.sub(replacement, "")
        return compiled
    except (re.error, IndexError, RecursionError, OverflowError) as exc:
        raise ValueError("正则表达式或替换内容无效") from exc


def normalize_rename(options):
    """工作流与独立工具只共享命名规则，不能在节点中启用原地改名。"""
    if not isinstance(options, dict) or options.keys() - _RENAME.keys():
        raise ValueError("未知的命名规则")
    opts = {**_RENAME, **options}
    for key, value in opts.items():
        if type(value) is not type(_RENAME[key]):
            raise ValueError("命名参数无效")
        if not isinstance(value, str):
            continue
        if key == "prefix_separator" and (len(value) > 32 or re.search(r"[/\\\x00-\x1f\x7f-\x9f]", value)):
            raise ValueError("分隔符最多 32 个字符，不能包含斜线或控制字符")
        # {prefix} 比旧字段多 3 个字符，按旧长度校验使转换前后都能加载。
        length = len(value) - 3 * value.count("{prefix}") if key == "template" else len(value)
        if "\0" in value or length > (32767 if key == "excel_file" else 512):
            raise ValueError("命名参数无效")
    # 旧预设和工作流只在读取时升级字段，不改动用户的普通文字或原配置。
    opts["template"] = opts["template"].replace("{sku}", "{prefix}")
    if opts["group"] == "sku":
        opts["group"] = "prefix"
    for key, low, high in (
            ("start", 0, 99999), ("digits", 1, 8), ("position", 0, 255), ("delete", 0, 255),
            ("match_column", 1, 100), ("data_column", 1, 100), ("excel_row_start", 1, 99999),
            ("prefix_part", 1, 255)):
        if not low <= opts[key] <= high:
            raise ValueError("命名参数超出范围")
    if opts["group"] not in ("all", "folder", "prefix"):
        raise ValueError("分组编号方式无效")
    template = opts["template"]
    if not template.strip() or re.search(r"[{}]", _FIELDS.sub("", template)):
        raise ValueError("命名模板为空或包含未知字段")
    if "{name}" in template and opts["pattern"]:
        _regex(opts["pattern"], opts["replacement"])
    if "{excel}" in template:
        table = Path(opts["excel_file"])
        if not table.is_absolute() or ".." in table.parts or table.suffix.lower() not in (".xlsx", ".xlsm"):
            raise ValueError("请选择本机 .xlsx 或 .xlsm 表格")
    return opts


def _keys(path):
    # 不把含点的主名误拆成主名和扩展名。精确路径也可以消除跨目录同名歧义。
    return {str(path).casefold(), path.name.casefold(), path.stem.casefold()}


def _mapping(paths, opts, check):
    from openpyxl import load_workbook
    path = opts["excel_file"]
    version = current_version(path)
    if not version:
        raise ValueError("表格不存在")
    match, data = opts["match_column"], opts["data_column"]
    counts = Counter(key for source in paths for key in _keys(source))
    mapping = {}
    first = min(match, data)
    try:
        book = load_workbook(io_path(path), read_only=True, data_only=True, keep_links=False)
        try:
            rows = book.active.iter_rows(min_row=opts["excel_row_start"], min_col=first,
                                         max_col=max(match, data), values_only=True)
            for i, row in enumerate(rows):
                if i % 256 == 0:
                    check()
                label, value = row[match-first], row[data-first]
                if label is None:
                    continue
                key = str(label).strip().casefold()
                if key in counts:
                    # None 标记一对多或多对一，空字符串单独表示空数据列。
                    mapping[key] = (None if key in mapping or counts[key] > 1 else
                                    "" if value is None else str(value))
        finally:
            book.close()
    except InterruptedError:
        raise
    except Exception as exc:
        raise ValueError("读取表格失败") from exc
    if current_version(path) != version:
        raise ValueError("表格已变化，请重新预览")
    return mapping, version


class _Names:
    def __init__(self, paths, opts, check):
        self.opts = opts
        self.counts = Counter()
        self.template = opts["template"]
        self.use_prefix = "{prefix}" in self.template or (opts["group"] == "prefix" and "{n}" in self.template)
        self.pattern = _regex(opts["pattern"], opts["replacement"]) if (
            "{name}" in self.template and opts["pattern"]) else None
        self.mapping, self.version = _mapping(paths, opts, check) if "{excel}" in self.template else ({}, "")

    def stem(self, path):
        p = self.opts
        original = path.stem
        prefix = ""
        if self.use_prefix:
            separator, part = p["prefix_separator"], p["prefix_part"]
            # 每个分隔符单独计段，自定义文本按字面匹配，保留开头及相邻分隔符产生的空段。
            pieces = original.split(separator, part) if separator else re.split(r"[\s_-]", original, maxsplit=part)
            if len(pieces) < part or not pieces[part-1].strip():
                raise ValueError("未找到指定的文件名片段")
            prefix = pieces[part-1]
        group = p["group"]
        key = path_key(path.parent) if group == "folder" else prefix if group == "prefix" else ""
        number = str(p["start"] + self.counts[key]).zfill(p["digits"])
        self.counts[key] += 1
        value = ""
        if self.version:
            values = [self.mapping[k] for k in _keys(path) if k in self.mapping]
            if not values:
                raise ValueError("表格未匹配")
            if len(values) > 1 or values[0] is None:
                raise ValueError("表格匹配不唯一，请用完整路径一一对应")
            value = values[0]
            if value.casefold().endswith(path.suffix.casefold()):
                value = value[:-len(path.suffix)]
            if not value.strip():
                raise ValueError("表格数据为空")
        start = p["position"]
        name = original[:start] + p["insert"] + original[start+p["delete"]:]
        if self.pattern:
            name = self.pattern.sub(p["replacement"], name)
        if ("{name}" in self.template and len(name) > 255) or len(value) > 255:
            raise ValueError("名称为空、过长、使用系统保留名或包含无效字符")
        fields = {"name": name, "original": original, "folder": path.parent.name,
                  "prefix": prefix, "n": number, "excel": value}
        stem = component(_FIELDS.sub(lambda m: fields[m[1]], self.template))
        component(stem + path.suffix)
        return stem


def rename_stems(paths, options):
    """按工作流原始匹配路径和分组顺序生成主名。最终冲突由工作流输出预检判断。"""
    paths = [Path(p) for p in paths]
    names = _Names(paths, normalize_rename(options), lambda: None)
    return [names.stem(path) for path in paths]


def _header(path, rules):
    # 仅取常规格式的头部属性。TIFF 插件在读头时已按 EXIF 调换尺寸。
    with (load_image(io_path(path)) if is_raw_path(path) else Image.open(io_path(path))) as image:
        result = {"format": image.format or ""}
        if rules - {"format", "filename"}:
            exif = image.getexif()
            w, h = image.size
            if image.format != "TIFF" and exif.get(ExifTags.Base.Orientation) in (5, 6, 7, 8):
                w, h = h, w
            result.update(size=f"{w}x{h}", orientation="横图" if w > h else "竖图" if h > w else "方图")
            if "date" in rules:
                result["date"] = capture_date(exif)
        return result


class _Archive:
    def __init__(self, options):
        if not isinstance(options, dict) or options.keys() - {"rule", "secondary", "pattern"}:
            raise ValueError("未知的归档规则")
        first, second = options.get("rule", "date"), options.get("secondary", "")
        if first not in _RULES or second not in ("", *_RULES) or first == second:
            raise ValueError("归档层级无效")
        self.rules = [first, second] if second else [first]
        pattern = options.get("pattern", r"^[^_\s-]+")
        enabled = "filename" in self.rules
        if not isinstance(pattern, str) or "\0" in pattern or len(pattern) > 512 or enabled and not pattern:
            raise ValueError("文件名正则无效")
        self.pattern = _regex(pattern) if enabled else None
        self.options = {"rule": first, "secondary": second, "pattern": pattern}

    def folder(self, root, path):
        fields = {}
        warnings = []
        if set(self.rules) - {"filename"}:
            try:
                fields = _header(path, set(self.rules))
            except Exception:
                warnings.append("无法读取图像属性")
        if self.pattern and (match := self.pattern.search(path.stem)):
            fields["filename"] = match[1] if self.pattern.groups else match[0]
        folder = root
        for rule in self.rules:
            try:
                part = component(fields.get(rule))
            except ValueError:
                part = "待整理"
                if not warnings:
                    warnings.append("字段缺失或无效，已归入待整理")
            folder /= part
        return folder, warnings


def normalize_archive(options):
    """归档预设只保存分类选项，不接收输出路径或原图操作。"""
    return _Archive(options).options


def _destination(tool, options, policy):
    inplace = options.get("in_place", False)
    if type(inplace) is not bool or tool not in ("rename", "archive") or inplace and tool != "rename":
        raise ValueError("文件操作方式无效")
    if policy is not None:
        if (not isinstance(policy, OutputPolicy) or "destination" in options or "in_place" in options
                or policy.mode == "overwrite" or policy.file_overwrite):
            raise ValueError("文件操作方式无效")
        if policy.at_source:
            if policy.root_dir != "":
                raise ValueError("文件操作方式无效")
            return policy
    elif inplace:
        return None
    else:
        # 兼容原先直接指定目标文件夹的调用，保持平铺输出。
        policy = OutputPolicy("custom", options.get("destination", ""), auto_subfolder=False, keep_structure=False)
    if not isinstance(policy.root_dir, str) or not Path(policy.root_dir).is_absolute():
        raise ValueError("请选择输出目录")
    root = Path(policy.root_dir)
    check_folder(root, root)
    return policy


def _temporary(source, path, materials):
    return (materials.is_temporary(source.entry_id) or path.is_relative_to(materials.extractor.cache)
            or path.is_relative_to(materials.extractor.clipboard))


def _copy_folder(policy, source, path, materials):
    if policy.at_source and _temporary(source, path, materials):
        raise ValueError("临时素材请另存到桌面或自定义目录")
    root = path.parent if policy.at_source else Path(policy.root_dir)
    return policy.folder(root, source.relative_path)


def _movable(source, path, materials, pending_source):
    if _temporary(source, path, materials):
        raise ValueError("临时素材仅可复制、另存或移出列表")
    if pending_source and pending_source(path):
        raise ValueError("未完成的批次仍需使用原图，请先续跑或改用复制")
    require_writable_file(path, replace=False)
    check_folder(path.parent, path.parent)


def _archive_targets(pending, folders, materials, check):
    def stamp(candidate):
        check()
        if materials.contains_path(candidate):
            raise NonFilePath("不能覆盖工作区原图")
        return file_stamp(candidate)

    reserved = Reservations(set(), folders, path_key, stamp)
    for row, path, folder, warnings in pending:
        try:
            target, _, numbered = reserved.allocate(folder, path.stem, path.suffix[1:], overwrite=False)
            component(target.name)
            row["path"] = str(target)
            if numbered:
                warnings.append("同名已自动编号")
            if warnings:
                row["warning"] = " · ".join(warnings)
        except InterruptedError:
            raise
        except (OSError, ValueError, RuntimeError) as exc:
            row["error"] = describe_error(exc)


def analyze(tool, sources, options, progress, materials, pending_source, policy: OutputPolicy | None = None):
    policy = _destination(tool, options, policy)
    params = {k: v for k, v in options.items() if k not in ("destination", "in_place")}
    paths = [Path(source.path) for source in sources]
    seen = {}
    folders = set()
    checked = set()
    pending = []
    if tool == "rename":
        names = _Names(paths, normalize_rename(params), lambda: progress(0, len(paths)))
    else:
        archive = _Archive(params)
    rows = []
    for i, (source, path) in enumerate(zip(sources, paths)):
        progress(i, len(paths))
        row = {"entry_id": source.entry_id, "source": source.path, "path": "",
               "source_version": source.source_version}
        rows.append(row)
        try:
            if not source.source_version or current_version(path) != source.source_version:
                raise ValueError("文件已变化，请刷新原图后重试")
            base = _copy_folder(policy, source, path, materials) if policy else path.parent
            folder = base
            if tool == "archive":
                folder, warnings = archive.folder(base, path)
            if policy and (folder, base) not in checked:
                check_folder(folder, base)
                checked.add((folder, base))
                folders.update(path_key(p) for p in (folder, *folder.parents))
            if tool == "archive":
                pending.append((row, path, folder, warnings))
                continue
            stem = names.stem(path)
            target = folder / (stem + path.suffix)
            row["path"] = str(target)
            if names.version:
                row["excel_version"] = names.version
            key = path_key(target)
            if key in seen:
                row["error"] = seen[key]["error"] = "本批目标重名"
                continue
            seen[key] = row
            if policy is None:
                _movable(source, path, materials, pending_source)
                if str(target) == str(path):
                    row.update(unchanged=True, warning="名称未变，跳过")
                    continue
            if materials.contains_path(target) or file_stamp(target):
                raise ValueError("目标已存在，未覆盖")
        except (OSError, ValueError, RuntimeError) as exc:
            row["error"] = describe_error(exc)
    # 保留相对目录后，某一行的文件名也可能是另一行需要新建的目录。
    if pending:
        _archive_targets(pending, folders, materials, lambda: progress(len(rows)-1, len(rows)))
    else:
        for key in seen.keys() & folders:
            seen[key]["error"] = "本批目标重名"
    return rows


def _commit(rows, policy, progress, materials, pending_source):
    for i, row in enumerate(rows):
        try:
            progress(i, len(rows))
            target = Path(row["path"])
            if policy is not None:
                source, = materials.select([row["entry_id"]])
                if (source.path != row["source"] or source.source_version != row["source_version"]
                        or current_version(source.path) != source.source_version):
                    raise ValueError("素材路径或版本已变化，请刷新后重试")
                base = _copy_folder(policy, source, Path(source.path), materials)
                check_folder(target.parent, base)
                io_path(target.parent).mkdir(parents=True, exist_ok=True)
                check_folder(target.parent, base)
            if row.get("unchanged"):
                if current_version(row["source"]) != row["source_version"]:
                    raise ValueError("文件已变化，请刷新原图后重试")
            else:
                change = manage(materials, entry_id=row["entry_id"], source_version=row["source_version"],
                                path=row["source"], action="copy" if policy is not None else "rename",
                                destination=str(target), pending_source=pending_source,
                                check=lambda: progress(i, len(rows)))
                if policy is None:
                    row["change"] = change
            row["done"] = True
        except InterruptedError:
            # 已提交行必须返回宿主，特别是原地改名后的新路径及撤销依据。
            for remaining in rows[i:]:
                remaining["cancelled"] = True
            break
        except (OSError, ValueError, RuntimeError) as exc:
            row["error"] = describe_error(exc)
            row["attempted"] = True
    return rows


def execute(tool, rows, options, progress, materials, pending_source, policy: OutputPolicy | None = None):
    policy = _destination(tool, options, policy)
    if not rows or any(row.get("error") or not row.get("path") for row in rows):
        raise ValueError("请先处理预览中的错误")
    if rows[0].get("excel_version") and current_version(options["excel_file"]) != rows[0]["excel_version"]:
        raise ValueError("表格已变化，请重新预览")
    return _commit([row.copy() for row in rows], policy, progress, materials, pending_source)


def undo(rows, progress, materials, pending_source):
    reverse = [{"entry_id": row["entry_id"], "source": row["change"]["path"], "reverting": True,
                "source_version": row["change"]["source_version"], "path": row["source"]} for row in rows]
    return _commit(reverse, None, progress, materials, pending_source)
