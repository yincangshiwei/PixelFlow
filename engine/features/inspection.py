"""批量文件工具的规格检查与 Excel 清单。只读取引擎登记的输入和预览。"""
from __future__ import annotations

import math
import re
import tempfile
from pathlib import Path

from PIL import ExifTags, Image

from core.diagnostics import safe_text
from core.image_io import load_image
from core.metadata_utils import FIELD_KEYS, FIELD_LABELS, capture_date, normalize_format_name, read_loaded_metadata
from engine.adapters.output_files import check_folder, file_stamp, path_key
from engine.adapters.paths import io_path, resolved_path
from engine.adapters.source_files import _exclusive_move, component
from engine.adapters.state import current_version, version
from engine.domain.output import OutputPolicy, OutputSource, Reservations


COLUMNS = {
    "name": "文件名", "path": "完整路径", "format": "格式", "width": "宽度 (px)", "height": "高度 (px)",
    "bytes": "体积 (B)", "dpi_x": "水平 DPI", "dpi_y": "垂直 DPI", **FIELD_LABELS,
    "date": "拍摄日期", "model": "设备型号", "error": "错误与提示",
}
_DEFAULT_COLUMNS = [key for key in COLUMNS if key not in (*FIELD_KEYS, "date", "model")]
_PRESET_FORMATS = {"jpg", "png", "webp", "bmp", "tiff", "gif", "avif", "ico", "raw", "mpo", "heic", "heif"}
_LIMITS = {
    "min_width": 999999, "max_width": 999999, "min_height": 999999, "max_height": 999999,
    "min_kb": 99999999, "max_kb": 99999999, "ratio_w": 99999, "ratio_h": 99999, "tolerance": 100,
}
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def _rules(options):
    if options.keys() - _LIMITS.keys() - {"alpha", "formats", "destination"}:
        raise ValueError("未知的质检规则")
    rules = {}
    for key, limit in _LIMITS.items():
        value = options.get(key, 0)
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError("质检数值超出范围")
        rules[key] = value
    for axis in ("width", "height", "kb"):
        upper = rules["max_" + axis]
        if upper and upper < rules["min_" + axis]:
            raise ValueError("质检上限不能小于下限")
    if bool(rules["ratio_w"]) != bool(rules["ratio_h"]):
        raise ValueError("比例宽高须同时填写或均为零")
    alpha = options.get("alpha", "any")
    formats = options.get("formats", [])
    if alpha not in ("any", "opaque", "transparent", "visible"):
        raise ValueError("透明度要求无效")
    if (not isinstance(formats, list) or len(formats) > 64 or
            not all(isinstance(v, str) and re.fullmatch(r"[A-Za-z0-9]{1,12}", v) for v in formats)):
        raise ValueError("允许的图片格式无效")
    return dict(rules, alpha=alpha, formats=list(dict.fromkeys(map(normalize_format_name, formats))))


def _report(options):
    columns = options.get("columns", _DEFAULT_COLUMNS)
    if (options.keys() - {"columns", "basename", "destination"} or not isinstance(columns, list)
            or not all(isinstance(k, str) and k in COLUMNS for k in columns)
            or len(columns) != len(set(columns)) or not {"name", "path"}.intersection(columns)):
        raise ValueError("请检查导出列，至少保留文件名或完整路径")
    stem = component(options.get("basename", "PixelFlow"))
    while stem.lower().endswith(".xlsx"):
        stem = component(stem[:-5])
    component(stem + ".xlsx")
    return columns, stem


def normalize_preset(tool: str, options: dict) -> dict:
    if tool not in ("check", "info") or not isinstance(options, dict) or "destination" in options:
        raise ValueError("请求含未声明的参数")
    if tool == "info":
        columns, stem = _report(options)
        return {"columns": list(columns), "basename": stem}
    rules = _rules(options)
    # 导入后每个限制都须能在面板中看到并取消。
    if not _PRESET_FORMATS.issuperset(rules["formats"]):
        raise ValueError("允许的图片格式无效")
    return rules


def _folders(options, destination: str, policy: OutputPolicy | None) -> tuple[Path, Path]:
    if policy is None:
        if not isinstance(destination, str):
            raise ValueError("请选择已有目录")
        root = folder = Path(destination)
    else:
        if (not isinstance(policy, OutputPolicy) or policy.at_source or not isinstance(policy.root_dir, str)
                or destination != "" or "destination" in options):
            raise ValueError("输出设置选项无效")
        root = Path(policy.root_dir)
        # 整批素材只写一份工作簿，不取任何一张图片的相对目录。
        folder = policy.folder(root, None)
    check_folder(folder, root)
    if policy is None and not io_path(root).is_dir():
        raise ValueError("请选择已有目录")
    return root, folder


def _target(folder, stem, sources):
    reserved = Reservations({path_key(Path(src)) for src in sources}, set(), path_key, file_stamp)
    target, _, _ = reserved.allocate(folder, stem, "xlsx", overwrite=False)
    return target


def _alpha(image):
    if not image.has_transparency_data:
        return "opaque"
    if "A" in image.getbands():
        with image.getchannel("A") as channel:
            low, high = channel.getextrema()
    else:
        # 调色板的透明索引可能未被使用。仅看通道或 tRNS 标签会误报。
        with image.convert("RGBA") as rgba, rgba.getchannel("A") as channel:
            low, high = channel.getextrema()
    return "opaque" if low == 255 else "empty" if high == 0 else "transparent"


def _dpi(image, exif):
    # JPEG 插件在缺少分辨率的 EXIF 中也返回 72 × 72，且可能将 X 值复制到 Y。
    # TIFF 插件缺轴时会填 1。两种情况都需要读原始字段。
    values = image.info.get("dpi") or (None, None)
    scale = 1
    no_density = image.format in ("JPEG", "MPO") and image.info.get("jfif_unit") not in (1, 2)
    if no_density or image.format == "TIFF" or not image.info.get("dpi"):
        unit = exif.get(296)
        if unit not in (2, 3):
            return None, None
        values = exif.get(282), exif.get(283)
        scale = 2.54 if unit == 3 else 1

    def number(value):
        try:
            n = float(value) * scale
            return round(n, 3) if 0 < n and math.isfinite(n) else None
        except (ValueError, TypeError, OverflowError, ZeroDivisionError):
            return None

    return number(values[0]), number(values[1])


def _attributes(row, path, columns):
    with load_image(io_path(path)) as image:
        exif = image.getexif()
        rotated = exif.get(274) in (5, 6, 7, 8)
        width, height = image.size[::-1] if rotated else image.size
        row.update(width=width, height=height, format=normalize_format_name(image.format).upper())
        if columns is None:
            row["alpha"] = _alpha(image)
            return
        if "dpi_x" in columns or "dpi_y" in columns:
            dpi = _dpi(image, exif)
            # Pillow 解码 TIFF 时已转正像素并移除方向标签，但 DPI 仍沿用原坐标。
            # 只有两轴 DPI 不同时需要查原方向，含无法靠宽高推断的方形 TIFF。
            if image.format == "TIFF" and dpi[0] != dpi[1]:
                with Image.open(io_path(path)) as header:
                    rotated = header.getexif().get(274) in (5, 6, 7, 8)
            row["dpi_x"], row["dpi_y"] = dpi[::-1] if rotated else dpi
        if "date" in columns:
            row["date"] = capture_date(exif) or None
        keys = set(FIELD_KEYS).intersection(columns)
        fields = read_loaded_metadata(image) if keys else {}
        if "model" in columns:
            model = exif.get(ExifTags.Base.Model) or ""
            fields["model"] = (model.decode("utf-8", errors="replace") if isinstance(model, bytes)
                               else str(model)).strip().rstrip("\0")
            keys.add("model")
        for key in keys:
            value = fields[key]
            text = _INVALID_XML.sub("�", value[:32767])
            if text != value:
                row["error"] = "元数据含非法字符或超过单元格长度，已替换或截短"
            row[key] = text or None


def _issues(row, rules):
    failed = []
    for key, unit, below, above in (
        ("width", 1, "宽度不足", "宽度超限"),
        ("height", 1, "高度不足", "高度超限"),
        ("kb", 1024, "体积不足", "体积超限"),
    ):
        actual = row.get("bytes" if key == "kb" else key)
        if actual is None:
            continue
        if actual < rules["min_" + key] * unit:
            failed.append(below)
        limit = rules["max_" + key]
        if limit and actual > limit * unit:
            failed.append(above)
    if "width" in row:
        actual = row["width"] * rules["ratio_h"]
        target = row["height"] * rules["ratio_w"]
        if abs(actual - target) * 100 > rules["tolerance"] * target:
            failed.append("宽高比不符")
        if rules["formats"] and row["format"].lower() not in rules["formats"]:
            failed.append("格式不符")
        alpha = row.get("alpha")
        if rules["alpha"] == "opaque" and alpha in ("transparent", "empty"):
            failed.append("含透明像素")
        elif rules["alpha"] == "transparent" and alpha == "opaque":
            failed.append("没有透明像素")
        elif rules["alpha"] in ("visible", "transparent") and alpha == "empty":
            failed.append("整图全透明")
    return failed


def _read(source, columns):
    path = Path(source.path)
    identity = {"entry_id": source.entry_id, "name": path.name, "path": str(path)}
    row = dict(identity, source_version="", error="")
    try:
        stamp = file_stamp(path)
        if stamp is None:
            row["error"] = "文件不存在或已移动"
            return row
        if resolved_path(path) != path or version(stamp) != source.source_version:
            row["error"] = "文件已变化，请刷新原图后重试"
            return row
        row.update(bytes=stamp[2], source_version=source.source_version)
        _attributes(row, path, columns)
    except Exception as exc:
        # 用户取消了“完整路径”时，解码器异常也不应泄露上级目录。
        detail = str(exc).replace(repr(str(io_path(path))), path.name).replace(str(path), path.name)
        row["error"] = "图片读取失败\n" + safe_text(detail, 512)
    if row["source_version"]:
        try:
            if current_version(path) == source.source_version:
                return row
        except (OSError, ValueError, RuntimeError):
            pass
        return dict(identity, source_version="", error="文件已变化，请刷新原图后重试")
    return row


def analyze(tool: str, sources: list[OutputSource], options: dict, progress,
            policy: OutputPolicy | None = None) -> list[dict]:
    if tool not in ("info", "check") or not isinstance(options, dict) or not sources:
        raise ValueError("图片检查参数无效或未选择素材")
    target = None
    if tool == "check":
        if policy is not None:
            raise ValueError("输出设置选项无效")
        rules = _rules(options)
        columns = None
    else:
        columns, stem = _report(options)
        if "path" not in columns and len({Path(s.path).name.casefold() for s in sources}) < len(sources):
            raise ValueError("有同名图片，请勾选完整路径以区分来源")
        if policy is not None or "destination" in options:
            _, folder = _folders(options, options.get("destination", ""), policy)
            target = _target(folder, stem, (s.path for s in sources))
    rows = []
    progress(0, len(sources))
    for n, source in enumerate(sources, 1):
        row = _read(source, columns)
        if columns is None:
            row["issues"] = _issues(row, rules)
        rows.append(row)
        progress(n, len(sources))
    if target:
        rows[0]["report_path"] = str(target)
    return rows


def _write(path, rows, columns, progress):
    from openpyxl import Workbook
    from openpyxl.cell import WriteOnlyCell
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    book = Workbook(write_only=True)
    sheet = book.create_sheet("PixelFlow")
    sheet.freeze_panes = "B2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(columns))}{len(rows) + 1}"
    header = []
    for idx, key in enumerate(columns, 1):
        width = {"name": 36, "path": 72, "error": 52}.get(key, 30 if key in FIELD_KEYS else 16)
        sheet.column_dimensions[get_column_letter(idx)].width = width
        cell = WriteOnlyCell(sheet, COLUMNS[key])
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="087869")
        header.append(cell)

    def as_cell(value):
        if not isinstance(value, str):
            return value
        cell = WriteOnlyCell(sheet, _INVALID_XML.sub("�", value))
        cell.data_type = "s"  # 文件名和元数据可能以 = 开头，不能让表格执行公式。
        return cell

    try:
        sheet.append(header)
        for n, row in enumerate(rows, 1):
            sheet.append([as_cell(row.get(key)) for key in columns])
            progress(n, len(rows))
        book.save(path)
    finally:
        # openpyxl 3.1.5 的 write_only 表有独立 XML 临时文件，异常中止时不会自动释放。
        if not sheet.closed:
            sheet.close()
        if sheet._writer and Path(sheet._writer.out).exists():
            sheet._writer.cleanup()
        book.close()


def export(rows: list[dict], options: dict, destination: str, progress,
           policy: OutputPolicy | None = None) -> str:
    """用引擎持有的预览写出，允许所有输入都已丢失时仍导出诊断。"""
    columns, stem = _report(options)
    if not 0 < len(rows) < 1048576:
        raise ValueError("每份表格可导出 1 至 1048575 张图片")
    progress(0, len(rows))
    root, folder = _folders(options, destination, policy)
    if "report_path" in rows[0]:
        target = Path(rows[0]["report_path"])
        if target.parent != folder or target.suffix != ".xlsx" or file_stamp(target) is not None:
            raise ValueError("表格目标已变化，请重新预览后导出")
    else:
        target = _target(folder, stem, (r["path"] for r in rows))
    if policy is not None:
        io_path(folder).mkdir(parents=True, exist_ok=True)
        check_folder(folder, root)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=io_path(folder), prefix=".pixelflow-", suffix=".xlsx", delete=False) as file:
            temp = Path(file.name)
            _write(file, rows, columns, progress)
        for n, row in enumerate(rows):
            if n % 128 == 0:
                progress(len(rows), len(rows))
            if row["source_version"] and current_version(row["path"]) != row["source_version"]:
                raise ValueError("原图已变化，请重新预览后导出")
        progress(len(rows), len(rows))
        check_folder(folder, root)
        if temp.is_symlink() or not temp.is_file() or not temp.stat().st_size:
            raise OSError("编码器未生成有效文件")
        _exclusive_move(temp, target)
        temp = None
        return str(target)
    finally:
        if temp and resolved_path(folder) == folder:
            temp.unlink(missing_ok=True)
