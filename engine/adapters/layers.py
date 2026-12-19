"""位图按像素、页面按厘米和磅排版，文字与图片使用相同锚点及边界。"""
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from core.processors.overlay_processor import _wrap_text, _measure_text_block
from engine.features.layers import POSITIONS
from .excel import lookup
from .fonts import font_warning
from .transparent import load_source


@dataclass
class Surface:
    index: int
    image: Image.Image
    x: int
    y: int
    detail: dict


def content(layer, filename, *, page=False, notes=None):
    if layer["source"] == "filename":
        return Path(filename).stem
    if layer["source"] == "excel":
        key = Path(filename).stem.lower()
        table = lookup(layer["excelFile"], layer["matchColumn"], layer["dataColumn"], layer["startRow"],
                       purpose="page" if page else "overlay")
        if key not in table:
            if notes is not None:
                notes.add(f"图层「{layer['name']}」的 Excel 未匹配到 {Path(filename).name}，已略过该层文字")
            return ""
        return table[key]
    return layer["content"]


def text_warnings(options, labels):
    """普通清单和工作流按同一次序检查各页首图，把缺字定位到实际用字的页。"""
    page = "overlay_layers" in options
    layers = [layer for layer in options["overlay_layers" if page else "elements"]
              if layer["visible"] and layer["type"] == "text"]
    if not layers:
        return []
    notes = set()
    for index,filename in enumerate(labels):
        if page and index % options["count_per_page"]:
            continue
        for layer in layers:
            text = content(layer,filename,page=page,notes=notes)
            if text:
                _,warning = font_warning(layer,text)
                if warning:
                    notes.add(warning)
    return sorted(notes)


def check_layer_size(width, height):
    if width < 1 or height < 1 or width*height > 32_000_000 or max(width, height) > 100000:
        raise ValueError(f"图层请求分辨率过大或无效 {width} × {height}")


def draw_text(layer, text, page, width, height, unit, details, *, max_height=None):
    path, warning = font_warning(layer, text)
    if warning:
        details["warning"] = warning
    draw = ImageDraw.Draw(Image.new("L", (1, 1)))
    scale = unit * 2.54 / 72 if page else 1
    size = max(1, round(layer["size"] * scale))
    minimum = max(1, round(min(layer["minSize"], layer["size"]) * scale))
    if layer["naturalText"] and layer["layoutMode"] == "free":
        # 旧预设的自由文字以 draw.text((x, y), ...) 定位，原点包含字体的上留白和
        # 负侧承。只把有字的区域栅格化，合成时还原该偏移。
        font = ImageFont.truetype(path, size)
        rendered, bbox, ink_w, ink_h = _measure_text_block(draw, text.split("\n"), font)
        check_layer_size(max(1, ink_w), ink_h)
        image = Image.new("RGBA", (max(1, ink_w), ink_h))
        ImageDraw.Draw(image).multiline_text((-bbox[0], -bbox[1]), rendered, font=font,
                                             fill=layer["color"], spacing=4)
        details.update(content=text[:256], font=font.getname()[0], font_size=size/scale,
                       overflow=False, ink_offset=(0, 0) if page else bbox[:2])
        return image
    align = layer["align"]
    def measure(sz):
        font = ImageFont.truetype(path, sz)
        lines = _wrap_text(draw, text, font, width) if layer["autoWrap"] else text.split("\n")
        return font, _measure_text_block(draw, lines, font, spacing=4, align=align)
    font, block = measure(size)
    limit = height or max_height
    def fits(box):
        return box[2] <= width and (not limit or box[3] <= limit)
    if layer["autoShrink"] and not fits(block):
        lo, hi = minimum, size-1
        while lo < hi:
            mid = (lo+hi+1)//2
            if fits(measure(mid)[1]):
                lo = mid
            else:
                hi = mid-1
        size = lo
        font, block = measure(size)
    rendered, bbox, ink_w, ink_h = block
    height = height or min(ink_h, max_height or ink_h)
    check_layer_size(width, height)
    details.update(content=text[:256], font=font.getname()[0], font_size=size/scale,
                   overflow=not fits(block))
    if details["overflow"]:
        details["warning"] = "，".join(filter(None, [warning, f"图层「{layer['name']}」内容超出文本框"]))
    image = Image.new("RGBA", (width, height))
    left = (width-ink_w) * {"left": 0, "center": .5, "right": 1}[align]
    top = (height-ink_h) * {"flex-start": 0, "center": .5, "flex-end": 1}[layer["vertical"]]
    ImageDraw.Draw(image).multiline_text((int(max(0, left))-bbox[0], int(max(0, top))-bbox[1]),
                                         rendered, font=font, fill=layer["color"], align=align, spacing=4)
    return image


def surface(index, layer, canvas, filename, *, units_per_cm=None, notes=None):
    width, height = canvas
    unit = units_per_cm or 1
    layout = layer["layoutMode"]
    margin = min(round(layer["margin"]*unit), (min(width, height)-1)//2) if layout == "anchor" else 0
    available_w, available_h = width-2*margin, height-2*margin
    details = {"index": index, "type": layer["type"], "name": layer["name"]}
    if layer["type"] == "image":
        with load_source(layer["asset"]) as asset:
            w = layer["width"]*unit
            h = w*asset.height/asset.width if layer["keepRatio"] else layer["height"]*unit
            if layer["keepRatio"] and layer["limitHeight"] and h > layer["height"]*unit:
                h = layer["height"]*unit
                w = h*asset.width/asset.height
            if units_per_cm is None:
                w, h = max(1, round(w)), max(1, round(h))
            scale = min(1, available_w/w, available_h/h) if layer["fit"] else 1
            size = max(1, round(w*scale)), max(1, round(h*scale))
            check_layer_size(*size)
            image = asset.resize(size, Image.Resampling.LANCZOS)
    else:
        text = content(layer, filename, page=units_per_cm is not None, notes=notes)
        if not text:
            return None
        w = max(1, int(width*layer["boxWidth"]/100) if layer["boxUnit"] == "percent"
                else round(layer["boxWidth"]*unit))
        h = round(layer["boxHeight"]*unit)
        constrain = layer["keepInside"] or layout == "anchor"
        if constrain:
            w, h = min(w, available_w), min(h, available_h)
        image = draw_text(layer, text, units_per_cm is not None, w, h, unit, details,
                          max_height=available_h if constrain else None)
    if layer["opacity"] != 100:
        image.putalpha(image.getchannel("A").point(lambda v: round(v*layer["opacity"]/100)))
    w, h = image.size
    if layout == "anchor":
        anchor = POSITIONS.index(layer["anchor"])
        x = round(margin+(available_w-w)*(anchor % 3)/2)+layer["offsetX"]*unit
        y = round(margin+(available_h-h)*(anchor // 3)/2)+layer["offsetY"]*unit
    elif layout == "percent":
        x, y = width*layer["x"]/100-w/2, height*layer["y"]/100-h/2
    else:
        x, y = layer["x"]*unit, layer["y"]*unit
        dx, dy = details.get("ink_offset", (0, 0))
        x, y = x+dx, y+dy
    if layer["keepInside"]:
        x = max(margin, min(x, width-w-margin))
        y = max(margin, min(y, height-h-margin))
    x, y = round(x), round(y)
    dx, dy = details.get("ink_offset", (0, 0))
    details.update(position=(x-dx,y-dy), box_size=image.size)
    return Surface(index, image, x, y, details)


def render_layers(layers, canvas, filename, unit=None, *, notes=None):
    for index, layer in enumerate(layers):
        if layer["visible"]:
            item = surface(index, layer, canvas, filename, units_per_cm=unit, notes=notes)
            if item is not None:
                yield item


def overlay(image, options, filename, capture=None):
    output = image.convert("RGBA")
    details = {"original_size": image.size, "overlays": []}
    notes = set()
    for layer in render_layers(options["elements"], image.size, filename, notes=notes):
        if capture is not None:
            capture(layer.index, layer.image, image)
        output.alpha_composite(layer.image, dest=(layer.x, layer.y))
        details["overlays"].append(layer.detail)
    notes.update(l["warning"] for l in details["overlays"] if "warning" in l)
    if notes:
        details["warning"] = "，".join(sorted(notes))
    return output, details
