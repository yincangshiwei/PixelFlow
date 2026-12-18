"""只从系统字体目录和获得授权的字体文件加载。"""
import os
import sys
from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

from .paths import io_path

FAMILIES = {
    "Microsoft YaHei": ("msyh.ttc", "msyhbd.ttc"),
    "SimSun": ("simsun.ttc",), "SimHei": ("simhei.ttf",), "KaiTi": ("simkai.ttf",),
    "Arial": ("arial.ttf", "arialbd.ttf"), "Georgia": ("georgia.ttf", "georgiab.ttf"),
    "Verdana": ("verdana.ttf", "verdanab.ttf"),
    "PingFang SC": ("PingFang.ttc",), "Hiragino Sans GB": ("Hiragino Sans GB.ttc",),
    "Noto Sans CJK SC": ("NotoSansCJK-Regular.ttc", "NotoSansCJK-Bold.ttc"),
    "DejaVu Sans": ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf"),
    "Liberation Sans": ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf"),
}


@lru_cache(maxsize=1)
def installed():
    if sys.platform == "win32":
        roots = [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
                 Path.home() / "AppData/Local/Microsoft/Windows/Fonts"]
    elif sys.platform == "darwin":
        roots = [Path("/System/Library/Fonts"), Path("/Library/Fonts"), Path.home() / "Library/Fonts"]
    else:
        roots = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts"),
                 Path.home() / ".local/share/fonts", Path.home() / ".fonts"]
    paths = {}
    for root in roots:
        if root.is_dir():
            for path in root.rglob("*"):
                if path.suffix.lower() in (".ttc", ".ttf", ".otf") and path.is_file():
                    paths.setdefault(path.name.lower(), str(path.resolve()))
    return {name: [paths[p.lower()] for p in names if p.lower() in paths]
            for name, names in FAMILIES.items() if names[0].lower() in paths}


def resolve_font(family, bold):
    choices = installed()
    if Path(family).is_absolute():
        file = io_path(family)
        if file.suffix.lower() not in {".ttc", ".ttf", ".otf"} or not file.is_file():
            raise ValueError(f"找不到自定义字体 {file}")
        return str(file), ""
    if not choices:
        raise ValueError("没有可用的系统字体，请为文字层选择字体文件")
    selected = family if family in choices else next(iter(choices))
    warning = "" if family == selected else f"缺少 {family}，使用 {selected} 代替"
    return choices[selected][-1 if bold else 0], warning


@lru_cache(maxsize=512)
def _missing(path, version, sample):
    font = ImageFont.truetype(path, 24)
    blank = bytes(font.getmask("\U0010ffff"))
    return "".join(ch for ch in sample if not ch.isspace() and bytes(font.getmask(ch)) == blank)


def font_warning(layer, text):
    path, warning = resolve_font(layer["fontFamily"], layer["bold"])
    missing = _missing(path, Path(path).stat().st_mtime_ns, "".join(dict.fromkeys(text))[:1024])
    if missing:
        warning = "，".join(filter(None, [warning, f"{layer['name']} 可能缺字 {missing[:20]}"]))
    return path, warning
