"""手工离线对照。运行 python -B tools/acceptance/smart_matting.py，逐行输出 JSON。

保留率、误保率取已知前景、背景内的平均不透明度，忽略 2 像素边界。
阴影单列，不把合理的半透明过渡计入误保。前景保留低于 95%、背景误保超过
2% 或孔洞和独立文字误保超过 5% 时标记复核。这些阈值仅用于筛查合成样本。
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

SIZE = (960, 800)


def bottle(layer, x=480, top=90, scale=1, color="#296a72", pale=False):
    draw = ImageDraw.Draw(layer)

    def box(l, t, r, b):
        return round(x+l*scale), round(top+t*scale), round(x+r*scale), round(top+b*scale)

    dark = "#dddcd8" if pale else "#263c44"
    draw.rounded_rectangle(box(-60, 0, 60, 145), round(12*scale), fill=dark)
    draw.rounded_rectangle(box(-160, 110, 160, 610), round(72*scale), fill=color,
                           outline=dark, width=max(1, round(3*scale)))
    draw.rounded_rectangle(box(-117, 235, 117, 449), round(9*scale), fill="#fbf8ed")
    draw.ellipse(box(-45, 264, 45, 354), fill="#cdbb89")
    draw.line(box(-64, 389, 64, 389), fill=dark, width=max(1, round(7*scale)))


def samples():
    for name in ("小主体", "白底浅色", "实心相框", "真实镂空", "独立文字",
                 "两件商品", "柔和阴影", "主体贴边", "杂乱背景"):
        bg = Image.new("RGB", SIZE, "white")
        product = Image.new("RGBA", SIZE)
        # 局部检查单独统计，避免小面积的错误被整张背景稀释。
        regions = {}
        if name in ("实心相框", "真实镂空"):
            draw = ImageDraw.Draw(product)
            draw.rectangle((220, 65, 740, 735), fill="#a56534", outline="#724730", width=7)
            draw.rectangle((242, 87, 718, 713), outline="#edc697", width=4)
            draw.rectangle((295, 140, 665, 660), fill="#cbd2db" if name=="实心相框" else (0, 0, 0, 0))
            region = Image.new("L", SIZE)
            region.paste(255, (300, 145, 660, 655))
            solid = name == "实心相框"
            regions["衬纸" if solid else "孔洞"] = region, solid
        elif name == "小主体":
            bottle(product, x=285, top=290, scale=.22)
        elif name == "白底浅色":
            bottle(product, color="#f3f2ee", pale=True)
        elif name == "两件商品":
            bottle(product, x=260)
            right = Image.new("RGBA", SIZE)
            bottle(right, x=730, top=344, scale=.60, color="#b56334")
            regions["左件"] = product.getchannel("A"), True
            regions["右件"] = right.getchannel("A"), True
            product.alpha_composite(right)
        elif name == "主体贴边":
            bottle(product, x=125)
        else:
            if name == "独立文字":
                code = Image.new("L", SIZE)
                ImageDraw.Draw(code).text((480, 758), "EG01-P68-4x6-F5-3814-R23-SW162-GM03-DB003",
                                         fill=255, font_size=28, anchor="mm")
                bg.paste("black", mask=code)
                regions["独立文字"] = code, False
            elif name == "柔和阴影":
                shadow = Image.new("L", SIZE)
                ImageDraw.Draw(shadow).ellipse((245, 665, 805, 737), fill=110)
                shadow = shadow.filter(ImageFilter.GaussianBlur(19))
                bg.paste("black", mask=shadow)
                regions["阴影"] = shadow, None
            elif name == "杂乱背景":
                draw = ImageDraw.Draw(bg)
                for y in range(0, SIZE[1], 70):
                    for x in range(0, SIZE[0], 90):
                        draw.rectangle((x, y, x+88, y+68), fill=(
                            105+(x+y)%145, 80+(x*3+y)%160, 70+(x+7*y)%175))
            bottle(product)
        bg.paste(product, mask=product)
        yield name, bg.convert("RGBA"), product.getchannel("A"), regions


def measure(alpha, truth, regions):
    values = np.asarray(alpha)

    def percent(mask):
        return round(float(values[mask].mean()) / 2.55, 3)

    foreground = np.asarray(truth.filter(ImageFilter.MinFilter(5))) == 255
    background = np.asarray(truth.filter(ImageFilter.MaxFilter(5))) == 0
    scores, flags = {}, []
    for label, (region, expected) in regions.items():
        pixels = np.asarray(region)
        if expected is None:
            area = (pixels > 15) & background
            background &= pixels == 0
        else:
            area = pixels >= 128
        scores[label] = value = percent(area)
        if expected and value < 95:
            flags.append(label + "漏抠")
        if expected is False and value > 5:
            flags.append(label + "误保")
    keep, leak = percent(foreground), percent(background)
    if keep < 95:
        flags.append("前景漏抠")
    if leak > 2:
        flags.append("背景误保")
    return dict(keep_pct=keep, leak_pct=leak, region_alpha_pct=scores, flags=flags)


def compare(processor):
    options = dict(processor.default_options(), enable_matting=True, matting_model="ben3",
                   enable_trim=False, enable_layout=False, matting_protect_interior=False)
    if "matting_smart" not in options:
        raise RuntimeError("当前处理器未接入智能抠图增强")
    for index, (name, source, truth, regions) in enumerate(samples()):
        # 常驻模型首次加载及预热不参与两组计时。
        if not index:
            processor.process(source.copy(), options)
        row = {"sample": name}
        for smart in (False, True):
            image = source.copy()
            start = perf_counter()
            result, info = processor.process(image, dict(options, matting_smart=smart))
            ms = round((perf_counter()-start)*1000, 1)
            assert result.size == source.size and result.mode == "RGBA"
            values = measure(result.getchannel("A"), truth, regions)
            if ImageChops.difference(result.convert("RGB"), source.convert("RGB")).getbbox():
                values["flags"].append("原图颜色变化")
            row["smart" if smart else "baseline"] = dict(values, ms=ms)
            if smart:
                row["device"] = info.get("matting_device")
                row["details"] = {k: v for k, v in info.items() if k.startswith("matting_smart")}
        print(json.dumps(row, ensure_ascii=False, allow_nan=False), flush=True)


def main():
    qa = ROOT / "build/acceptance"
    qa.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="smart-matting-", dir=qa) as tmp:
        home = Path(tmp)
        tempfile.tempdir = tmp
        os.environ.update(TMP=tmp, TEMP=tmp, TMPDIR=tmp, HF_HUB_OFFLINE="1",
                          TRANSFORMERS_OFFLINE="1", HF_HOME=str(home/"cache/hf"),
                          TORCH_HOME=str(home/"cache/torch"), PYTHONDONTWRITEBYTECODE="1")
        # 沿用项目的真实模型解释器，设置与临时文件只在本次验收目录写入。
        from engine.bootstrap import configure
        configure(home, ROOT)
        from core.matting.inference import shutdown_matting_workers
        from core.processors.transparent_processor import TransparentImageProcessor
        try:
            compare(TransparentImageProcessor())
        finally:
            shutdown_matting_workers()


if __name__ == "__main__":
    main()
