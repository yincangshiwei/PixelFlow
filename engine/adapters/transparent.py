"""透明图单项执行。预览、批处理和工作流使用相同的色彩转换与编码规则。"""
from __future__ import annotations

from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageCms

from core.image_io import load_image
from core.diagnostics import describe_error
from core.processors.transparent_processor import TransparentImageProcessor
from engine.adapters.output_commit import check_source, commit_file
from engine.adapters.paths import io_path
from engine.domain.output import OutputTarget
from engine.features.transparent import check_capabilities, jpg_background, normalize_options

_SRGB = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))
_SRGB_BYTES = _SRGB.tobytes()


class ImageProcessor(Protocol):
    def process(self, img: Image.Image, options: dict) -> tuple[Image.Image, dict]: ...


def prepare_matting_device(options: dict) -> None:
    """调用方持有设备锁。只保留当前模型的常驻进程，给下一批推理留出显存。"""
    from core.matting.inference import shutdown_matting_workers
    from core.upscale import imagesr, dlss5
    imagesr.shutdown()
    dlss5.shutdown_upscale_sessions()
    shutdown_matting_workers(keep_model=options["matting_model"])


def load_source(path: str | Path) -> Image.Image:
    """解码 RAW 或普通图，按 EXIF 转正。嵌入 ICC 时先转 sRGB，保留原始 Alpha。"""
    with load_image(io_path(path), apply_exif_transpose=True) as src:
        icc = src.info.get("icc_profile")
        if icc:
            try:
                profile = ImageCms.ImageCmsProfile(BytesIO(icc))
                if src.mode in ("CMYK", "LAB"):
                    color, alpha = src, 255
                else:
                    rgba = src.convert("RGBA")
                    alpha = rgba.getchannel("A")
                    color = src.convert("L") if src.mode in ("L", "LA") else rgba.convert("RGB")
                result = ImageCms.profileToProfile(color, profile, _SRGB, outputMode="RGB")
                result.putalpha(alpha)
            except (ImageCms.PyCMSError, OSError, ValueError, TypeError) as exc:
                raise ValueError(f"无法将源 ICC 配置转换到 sRGB：{exc}") from exc
        else:
            result = src.convert("RGBA")
    # 输出重新写入目标 ICC。旧 EXIF 方向及调色板的透明索引不能跟随转正后的像素。
    result.info.clear()
    result.info["color_conversion"] = "ICC → sRGB" if icc else "无 ICC，按 sRGB 处理"
    return result


def flatten_jpg(img: Image.Image, background: str) -> Image.Image:
    """仅对最终画面铺底。不可直接丢弃透明像素的 Alpha。"""
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    if rgba.getchannel("A").getextrema() == (255, 255):
        return rgba.convert("RGB")
    base = Image.new("RGBA", rgba.size, background)
    return Image.alpha_composite(base, rgba).convert("RGB")


def save_image(img: Image.Image, options: dict, path: Path) -> dict:
    """写入临时文件。调用者先用 load_source 转到 sRGB，最终发布由 commit_file 负责。"""
    fmt = options["output_format"]
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    details = {
        "output_size": rgba.size, "alpha_range": rgba.getchannel("A").getextrema(),
        "output_color_space": "sRGB", "output_format": fmt,
    }
    if fmt == "jpg":
        background = jpg_background(options)
        rgb = flatten_jpg(rgba, background)
        rgb.save(path, "JPEG", quality=95, subsampling=0, icc_profile=_SRGB_BYTES)
        details.update(jpg_background=background, quality=95, subsampling=0)
    elif fmt == "png":
        rgba.save(path, "PNG", icc_profile=_SRGB_BYTES)
    elif fmt == "webp":
        rgba.save(path, "WEBP", quality=95, icc_profile=_SRGB_BYTES)
        details.update(quality=95)
    else:
        raise ValueError(f"透明图不支持该格式：{fmt}")
    return details


def run_image(
    item: OutputTarget,
    options: dict,
    *,
    confirm_overwrite: bool = False,
    cancelled: Callable[[], bool] | None = None,
    processor: ImageProcessor | None = None,
    before_commit: Callable[[], object] | None = None,
) -> dict:
    """执行一项目标。模型能力由宿主显式注入，默认禁止接入旧版用户环境。"""
    options = normalize_options(options)
    if item.format != options["output_format"] or bool(item.extra) != options["keep_matting"]:
        raise ValueError("输出格式或透明副本选项已变化，请重新规划")
    check_capabilities(options, matting_available=processor is not None)
    if processor is None:
        processor = TransparentImageProcessor()
    if cancelled and cancelled():
        raise InterruptedError("处理已取消")
    check_source(item)
    with load_source(item.source) as source:
        if cancelled and cancelled():
            raise InterruptedError("处理已取消")
        image, details = processor.process(source, options.copy())
        details["color_conversion"] = source.info["color_conversion"]
        return write_result(
            item, image, details, options,
            confirm_overwrite=confirm_overwrite, cancelled=cancelled, before_commit=before_commit,
        )


def write_result(
    item: OutputTarget,
    image: Image.Image,
    details: dict,
    options: dict,
    *,
    confirm_overwrite: bool = False,
    cancelled: Callable[[], bool] | None = None,
    before_commit: Callable[[], object] | None = None,
) -> dict:
    """同一轮推理的主图及副本分开提交，移除不可序列化的 PIL 资源。"""
    kept = details.pop("_matting_keep_img", None)
    if item.format != options["output_format"]:
        raise ValueError("输出格式已变化，请重新规划")

    def encode_main(pending: Path) -> None:
        details.update(save_image(image, options, pending))

    path = commit_file(item, encode_main, confirm_overwrite=confirm_overwrite, cancelled=cancelled,
                       before_commit=before_commit)
    matting_path = None
    warnings = list(item.warnings)
    if item.extra:
        try:
            if kept is None:
                raise ValueError("处理器未返回布局前的透明图")
            matting_path = commit_file(
                item, lambda p: save_image(kept, {"output_format": "png"}, p),
                extra=True, confirm_overwrite=confirm_overwrite, cancelled=cancelled,
            )
            details["matting_keep_size"] = kept.size
            details["matting_keep_path"] = matting_path
        except Exception as exc:
            # 主图已提交，附图失败或被取消都不能令续跑覆盖已经完成的主图。
            details["matting_keep_error"] = describe_error(exc)
            warnings.append("透明副本未写出 · " + details["matting_keep_error"])
    return {
        "path": path, "matting_path": matting_path,
        "width": image.width, "height": image.height, "format": item.format,
        "warnings": warnings, "details": details,
    }
