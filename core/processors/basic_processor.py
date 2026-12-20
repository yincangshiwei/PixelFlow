"""
基础处理的默认参数与色彩模式转换。参数由 BasicService 校验和规范化。
"""
from PIL import Image

from core.base_processor import BaseProcessor
from core.geometry import apply_geometry, default_geometry, active_geometry
from core.precision import default_precision


def default_basic_options() -> dict:
    """出厂默认参数（BasicService / 预设与此保持一致）。"""
    return {
        "geometry": default_geometry(),
        "sizes": [],
        "precision": default_precision(),
        "enable_compress": False,
        "compress_mode": "quality",
        "quality": 85,
        "target_size_kb": 500,
        "enable_format": False,
        "output_format": "png",
        "enable_dpi": False,
        "dpi": 300,
        "enable_rename": False,
        "prefix_mode": "custom",
        "prefix": "",
        "start_index": 1,
        "digits": 3,
    }


class BasicProcessor(BaseProcessor):
    """按目标格式适配图片的色彩模式和透明通道。"""

    name = "基础处理"
    description = "旋转翻转、裁剪、尺寸调整、格式转换、精准压缩、DPI 和编号"
    icon = "⚙"
    preset_id = "basic_process"

    def default_options(self) -> dict:
        return default_basic_options()

    def process(self, img: Image.Image, options: dict) -> tuple[Image.Image, dict]:
        """
        格式转换在这里适配色彩模式。输出规划器负责重命名，编码器负责压缩和写入 DPI。
        DPI 仅作为密度元数据保存，不改变像素尺寸。
        """
        details = {"original_size": img.size, "original_mode": img.mode}
        geometry = options.get("geometry")
        if geometry and active_geometry(geometry):
            img, changes = apply_geometry(img, geometry)
            details.update(changes)

        output_fmt = options.get("output_format", "png") if options.get("enable_format") else None
        if output_fmt:
            output_fmt = str(output_fmt).lower().strip()
            if output_fmt == "jpeg":
                output_fmt = "jpg"

        # 仅在启用格式转换时做色彩模式适配；
        # 未转换格式时保持原 mode，避免「仅改 DPI / 仅重命名」时无谓转色导致画质/体积变化。
        if output_fmt in ("jpg", "bmp"):
            if img.mode in ("RGBA", "LA", "P"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                if img.mode in ("RGBA", "LA"):
                    background.paste(img, mask=img.split()[-1])
                else:
                    background.paste(img)
                img = background
                details["mode_converted"] = "RGBA→RGB (白底合并)"
            elif img.mode != "RGB":
                img = img.convert("RGB")
        elif output_fmt in ("png", "webp"):
            if img.mode != "RGBA":
                img = img.convert("RGBA")

        if options.get("enable_dpi"):
            details["dpi"] = int(options.get("dpi", 300))

        details["output_format"] = output_fmt or "原格式"
        return img, details
