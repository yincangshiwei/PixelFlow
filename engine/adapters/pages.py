"""同一页的排版、压缩和覆盖层，供交互预览与三个文档适配器使用。"""
import math
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from PIL import Image

from core.image_io import is_raw_path
from core.image_processor import compress_to_target_size
from core.processors.img2doc_processor import compute_uniform_ratio, normalize_image_to_ratio
from engine.adapters.layers import render_layers
from engine.adapters.transparent import load_source
from engine.adapters.output_files import file_stamp
from engine.adapters.paths import io_path


@dataclass
class Picture:
    data: bytes
    box: tuple[float, float, float, float]
    name: str
    paragraph: bool = False
    layer_index: int | None = None

    def decoded(self):
        with Image.open(BytesIO(self.data)) as image:
            return image.convert("RGBA")


def page_size(opts):
    scale = min(60, 4096/max(opts["width_cm"], opts["height_cm"]))
    return round(opts["width_cm"]*scale), round(opts["height_cm"]*scale)


def raster(size, pictures, capture=None):
    paper = Image.new("RGBA", size, "white")
    for picture in pictures:
        x, y, w, h = picture.box
        scaled = (max(1, round(w)), max(1, round(h)))
        if scaled[0]*scaled[1] > 32000000:
            raise ValueError("页面图形超出渲染上限")
        image = picture.decoded().resize(scaled, Image.Resampling.LANCZOS)
        if capture is not None and picture.layer_index is not None:
            # compose 按照片、叠加层的顺序输出。第一层画上去前的纸面已包含占位后的排版。
            capture(picture.layer_index, image, paper)
        paper.alpha_composite(image, (round(x), round(y)))
    return paper


def png(image):
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def prepared(member, ratio, opts, notes):
    if file_stamp(member.path) != member.stamp:
        raise ValueError(f"排版输入已变化 {member.label}")
    with load_source(member.path) as source:
        image = source
        if ratio:
            w, h = source.size
            factor = max(w/h/ratio, h*ratio/w)
            if factor*w*h > 80000000 or (opts["uniform_fill_mode"] == "blur" and factor**2*w*h > 80000000):
                raise ValueError("统一比例后的图片过大，请调整比例或填充方式")
            image = normalize_image_to_ratio(source, ratio, opts["uniform_fill_mode"], opts["uniform_fill_color"])
        if not opts["compress_enabled"]:
            return image.size, png(image)
        fmt = opts["compress_format"]
        if fmt == "JPEG" and image.mode == "RGBA" and image.getchannel("A").getextrema()[0] < 255:
            notes.add("透明图片改用 PNG 嵌入以保留边缘")
            return image.size, png(image)
        if fmt == "JPEG":
            image = image.convert("RGB")
        _, q, actual = compress_to_target_size(image, opts["compress_target_kb"], fmt)
        if actual > opts["compress_target_kb"]:
            notes.add("部分图片达到最低质量，仍超过目标大小")
        buffer = BytesIO()
        image.save(buffer, fmt, quality=q)
        if fmt == "WEBP":
            # Office 及 ReportLab 不能可靠嵌入 WebP，使用相同压缩后的像素封装为 PNG。
            notes.add("WebP 压缩后的像素以 PNG 嵌入，文档体积可能大于压缩目标")
            with Image.open(BytesIO(buffer.getvalue())) as decoded:
                return image.size, png(decoded)
        return image.size, buffer.getvalue()


def source_size(path):
    """读取转正后的尺寸。RAW 和依赖实际解码的格式继续走主解码器。"""
    if not is_raw_path(path):
        with Image.open(io_path(path)) as image:
            if image.format in ("JPEG", "PNG", "WEBP", "BMP", "GIF"):
                if image.format == "PNG" and not image.info.get("exif"):
                    # PNG.getexif() 在头部无 eXIf 时会解码整图以查找尾部元数据。
                    return image.size
                if image.getexif().get(274) in (5, 6, 7, 8):
                    return image.height, image.width
                return image.size
    with load_source(path) as image:
        return image.size


def uniform_ratio(members, options, *, size_of=None, cancelled=lambda: False):
    if not options["uniform_ratio_enabled"]:
        return None
    sizes = []
    if options["uniform_ratio_mode"] == "auto":
        for m in members:
            if cancelled():
                raise InterruptedError("已取消排版")
            sizes.append(size_of(m) if size_of else source_size(m.path))
    return compute_uniform_ratio(sizes, options["uniform_ratio_mode"],
                                 options["uniform_ratio_w"], options["uniform_ratio_h"])


def grid(sizes, width, height, top, bottom, unit, options):
    count = len(sizes)
    cols = min(count, options["max_cols"])
    rows = math.ceil(count/cols)
    gap = min(.3*unit, width/(cols*3), height/(rows*3))
    available = height-top-bottom-gap*(rows-1)
    if available < rows:
        raise ValueError("图层已占满页面，请缩小占用空间或调整位置")
    cell = (width-gap*(cols-1))/cols
    heights = [max(cell*h/w for w, h in sizes[start:start+cols]) for start in range(0, count, cols)]
    if not options["keep_ratio"]:
        heights = [available/rows]*rows
    scale = min(1, available/sum(heights))
    y = top+(available-sum(heights)*scale)/2
    cell *= scale
    for row, row_height in enumerate(heights):
        group = sizes[row*cols:row*cols+cols]
        space = max(0, width-(len(group)*cell+(len(group)-1)*gap))
        x = space*{"left": 0, "center": .5, "right": 1}[options["row_align"]]
        h = row_height*scale
        for iw, ih in group:
            used = cell*ih/iw if options["keep_ratio"] else h
            yield (x, y+(h-used)/2, cell, used)
            x += cell+gap
        y += h+gap


def compose(members, options, ratio, notes, cancelled=lambda: False):
    width, height = page_size(options)
    unit = width/options["width_cm"]
    layers = options["overlay_layers"]
    word = options["format"] == "DOCX"
    top = 0
    bottom = .5*unit if word else 0
    overlays = []
    for layer in render_layers(layers, (width, height), members[0].label, unit, notes=notes):
        w, h = layer.image.size
        if warning := layer.detail.get("warning"):
            notes.add(warning)
        x, y = layer.x, layer.y
        if word:
            bottom += h+.15*unit
        elif layers[layer.index]["placement"] == "reserved":
            if y+h/2 <= height/2:
                top = max(top, y+h+.2*unit)
            else:
                bottom = max(bottom, height-y+.2*unit)
        overlays.append(Picture(png(layer.image), (x,y,w,h), layer.detail.get("content", layer.detail["name"]),
                                word, layer.index))
    if word:
        y = height-bottom
        for overlay in overlays:
            _, _, w, h = overlay.box
            overlay.box = ((width-w)/2, y, w, h)
            y += h+.15*unit
    photos, sizes = [], []
    for m in members:
        if cancelled():
            raise InterruptedError("已取消排版")
        size, data = prepared(m, ratio, options, notes)
        sizes.append(size)
        photos.append(data)
    boxes = grid(sizes, width, height, top, bottom, unit, options)
    pictures = [Picture(data, box, Path(member.label).name) for data, box, member in zip(photos, boxes, members)]
    return pictures + overlays
