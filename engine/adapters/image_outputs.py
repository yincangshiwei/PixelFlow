"""逐图功能共享的编码和元数据写出。预览与导出都使用同一组参数。"""
from io import BytesIO
from pathlib import Path
from shutil import copyfile

from PIL import Image
from core.geometry import active_geometry
from core.image_io import is_raw_path
from core.metadata_utils import (
    detect_true_format, fields_for_format, normalize_format_name, normalize_keywords, write_image_metadata,
    resolve_field_value,
)
from core.precision import compress_to_limit
from .transparent import _SRGB_BYTES, flatten_jpg
from .output_commit import commit_file
from .paths import io_path
from .excel import lookup


def encode_image(image, destination, fmt, options, details, warnings, cancelled=lambda: False, *, saved_pixels=None):
    """写入提交临时文件或试压缓冲。质量搜索使用同一份 ICC、DPI 和编码器参数。"""
    if fmt in {"jpg", "bmp"} and image.mode != "RGB":
        image = flatten_jpg(image, "#FFFFFF")
    codec = {"jpg": "JPEG", "png": "PNG", "bmp": "BMP", "webp": "WEBP",
             "tiff": "TIFF", "gif": "GIF"}[fmt]
    kwargs = {}
    if fmt not in {"bmp", "gif"}:
        kwargs["icc_profile"] = _SRGB_BYTES
    if options.get("enable_dpi"):
        dpi = options["dpi"]
        if fmt in {"gif", "webp"}:
            warnings.append(f"{fmt.upper()} 编码器不写入 DPI")
        else:
            kwargs["dpi"] = (dpi, dpi)
    best = None
    if fmt in {"jpg", "webp"}:
        compress = options.get("enable_compress")
        quality = options["quality"] if compress or options.get("engine") else 95
        if compress and options["compress_mode"] == "size":
            trial = compress_to_limit(image, codec, kwargs, options, details, warnings, cancelled)
            best, quality = trial.data, trial.quality
            details["compression_size"] = trial.image.size
            if saved_pixels is not None and trial.image is not image:
                # 工作流后续步骤继续使用缩放后的无损像素，避免回读 JPG / WebP。
                saved_pixels.append(trial.image)
        kwargs["quality"] = details["quality"] = quality
    if cancelled():
        raise InterruptedError("已取消编码")
    if best is not None:
        # 复用二分搜索的获选码流，不再做一次全图编码。
        if isinstance(destination, BytesIO):
            destination.write(best.getbuffer())
        else:
            Path(destination).write_bytes(best.getbuffer())
    else:
        image.save(destination, codec, **kwargs)
    details["bytes"] = destination.tell() if isinstance(destination, BytesIO) else Path(destination).stat().st_size


def _within_target(source, image, fmt, options, details):
    """只复用当前步骤实际读取的同格式文件。调用点已经完整解码并按 EXIF 转正。"""
    if (not source or fmt not in ("jpg", "webp") or not options.get("enable_compress")
            or options["compress_mode"] != "size" or not options.get("precision", {}).get("keep_smaller")
            or options.get("enable_dpi") or active_geometry(options.get("geometry", {}))
            or is_raw_path(source)):
        return False
    current = io_path(source)
    size = current.stat().st_size
    limit = options["target_size_kb"] * 1024
    if size > limit or detect_true_format(current) != fmt:
        return False
    details.update(original_encoding=True, bytes=size, target_bytes=limit, compression_size=image.size)
    return True


def preview_encoding(image, fmt, options, details, cancelled, *, source=None):
    """先对原尺寸图片编码回读，再由视口裁切或缩放。"""
    warnings = details["warnings"] = [details["warning"]] if details.get("warning") else []
    if _within_target(source, image, fmt, options, details):
        return image
    with BytesIO() as data:
        encode_image(image, data, fmt, options, details, warnings, cancelled)
        data.seek(0)
        with Image.open(data) as decoded:
            return decoded.copy()


def _copy_eligible(options):
    return (options.get("enable_format") is False and not options.get("enable_dpi")
            and not options.get("enable_compress") and not active_geometry(options.get("geometry", {})))


def copy_renamed(target, options, *, confirm_overwrite, cancelled, before_commit=None):
    """纯编号时保留源文件字节。仅对能轻量校验的原格式走快路径。"""
    if (not options["enable_rename"] or not _copy_eligible(options)
            or target.format not in {"jpg", "png"} or is_raw_path(target.source)):
        return None
    source = io_path(target.source)
    with Image.open(source) as image:
        # ICC 转换错误、多帧、伪扩展名等继续交给原有处理器判定。
        if (normalize_format_name(image.format) != target.format
                or image.info.get("icc_profile") or getattr(image, "is_animated", False)):
            return None
        w, h = image.size
        if target.format == "jpg":
            if image.getexif().get(274) in (5, 6, 7, 8):
                w, h = h, w
            # JPEG 的 verify() 不检查压缩流。让解码器按缩略尺寸读到末尾以拦截截断。
            image.draft(None, (1, 1))
            image.load()
        else:
            if image.info.get("exif") or image.info.get("XML:com.adobe.xmp"):
                return None
            image.verify()  # PNG 校验各数据块 CRC，不分配全尺寸像素。
    path = commit_file(target, lambda temp: copyfile(source, temp),
                       confirm_overwrite=confirm_overwrite, cancelled=cancelled, before_commit=before_commit)
    return {"path": path, "format": target.format, "width": w, "height": h,
            "warnings": list(target.warnings),
            "details": {"original_encoding": True, "original_size": (w, h),
                        "original_mode": "RGBA", "output_format": "原格式"}}


def save_processed(image, target, options, details, *, confirm_overwrite, cancelled, before_commit=None,
                   saved_pixels=None):
    warnings = list(target.warnings)
    if (reason := details.get("warning")) and reason not in warnings:
        warnings.append(reason)
    def encode(path):
        if (_within_target(target.source, image, target.format, options, details)
                or _copy_eligible(options) and detect_true_format(io_path(target.source)) == target.format):
            copyfile(io_path(target.source), path)
            details["original_encoding"] = True
        else:
            encode_image(image, path, target.format, options, details, warnings, cancelled, saved_pixels=saved_pixels)
    output = commit_file(target, encode, confirm_overwrite=confirm_overwrite,
                         cancelled=cancelled, before_commit=before_commit)
    width, height = details.get("compression_size", image.size)
    return {"path": output, "format": target.format, "width": width, "height": height,
            "warnings": warnings, "details": details}


def metadata_fields(options, filename):
    if options["clear_all"]:
        return {}
    result = {}
    for key, config in options["fields"].items():
        if not config["enabled"]:
            continue
        table = None
        if config["source"] == "excel":
            table = lookup(config["excel_file"], config["match_column"],
                           config["data_column"], config["excel_row_start"])
            if Path(filename).stem.casefold() not in table:
                raise ValueError(f"表格未匹配到 {Path(filename).name}，已停止写入以免误清空字段")
        value = resolve_field_value(config["source"], config["value"], filename, table)
        result[key] = normalize_keywords(value) if key == "keywords" else value
    return result


def save_metadata(target, options, *, confirm_overwrite, cancelled, original_name=None, before_commit=None):
    fields = metadata_fields(options, original_name or target.source)
    missing = set(fields).difference(fields_for_format(target.format))
    if missing:
        raise ValueError(f"{target.format.upper()} 不支持写入字段 {', '.join(sorted(missing))}")
    details = write_image_metadata(
        target.source, target.path, fields, clear_all=options["clear_all"],
        target_format=target.format if options["enable_convert"] else None,
        enable_convert=options["enable_convert"], target=target,
        confirm_overwrite=confirm_overwrite, cancelled=cancelled, before_commit=before_commit,
    )
    warnings = list(target.warnings)
    if details.get("format_note"):
        warnings.append(details["format_note"])
    with Image.open(io_path(target.path)) as saved:
        w, h = saved.size
        if saved.getexif().get(274) in (5, 6, 7, 8):
            w, h = h, w
    return {"path": target.path, "format": target.format, "width": w, "height": h,
            "warnings": warnings, "details": details}
