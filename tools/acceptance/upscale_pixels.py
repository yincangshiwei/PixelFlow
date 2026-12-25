"""在独立进程中对照高清放大的像素路径，不启动模型或 DLSS。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

from PIL import Image, ImageDraw

from memory_usage import peak_mib

ROOT = Path(__file__).resolve().parents[2]
SIZE = (3840, 2160)
ROUNDS = 5


def _sample(mode, size):
    image = Image.new(mode, size, (16, 100, 71, 0))
    draw = ImageDraw.Draw(image)
    w, h = size
    draw.ellipse((10, 20, w-30, h-40), fill=(170, 52, 124, 230))
    draw.rectangle((w//3, h//4, 2*w//3, h//2), fill=(3, 4, 19, 255))
    for a in range(256):
        draw.line((a, 0, a, h//2), fill=(255-a, 17, 104, a))
    return image


def _legacy_protect(image):
    r, g, b, alpha = image.split()
    mask = alpha.point(lambda v: 255 if v == 0 else 0)
    if not mask.getextrema()[1]:
        return image
    black = Image.new("L", image.size, 0)
    channels = tuple(Image.composite(black, band, mask) for band in (r, g, b))
    return Image.merge("RGBA", (*channels, alpha))


def _frames(which, protect):
    from core.upscale import dlss5
    from core.rust_pixels import bundled_pixels

    if (bundled_pixels() is not None) != (which == "rust"):
        raise RuntimeError("实际像素库状态与对照项不符，请检查 build/native/pixels.dll")
    alpha = _sample("RGBA", SIZE).getchannel("A")
    times = []
    for index in range(ROUNDS):
        # 从读完原生输出开始计时，包括返回帧复制、转成 Pillow 图像和 Alpha 还原。
        frame = bytearray((53, 162, 17, 3)) * (SIZE[0] * SIZE[1])
        start = time.perf_counter()
        if which == "original":
            frame = bytes(frame)
            image = Image.frombytes("RGBA", SIZE, frame)
            image.putalpha(alpha)
            if protect:
                image = _legacy_protect(image)
        else:
            image = dlss5._finish_frame(frame, SIZE, SIZE, alpha, protect)
        times.append(time.perf_counter() - start)
        if index + 1 < ROUNDS:
            del image, frame
    return _summary(times, image)


def _imagesr(which, mode, factor):
    from core.upscale import imagesr

    source = _sample(mode, tuple(n // factor for n in SIZE))
    times = []
    with TemporaryDirectory(dir=ROOT / "build/acceptance") as folder:
        path, output = Path(folder) / "in.png", Path(folder) / "out.png"
        _sample("RGB", SIZE).save(output, compress_level=1)
        for index in range(ROUNDS):
            start = time.perf_counter()
            if which == "original":
                alpha = source.convert("RGBA").getchannel("A") if source.has_transparency_data else None
                source.convert("RGB").save(path, compress_level=1)
                with Image.open(path) as opened:
                    rgb = opened.convert("RGB")
                with Image.open(output) as opened:
                    image = opened.copy()
            else:
                alpha = imagesr._write_source(source, path)
                with Image.open(path) as opened:
                    opened.load()
                    rgb = opened if opened.mode == "RGB" else opened.convert("RGB")
                image = imagesr._read_result(output, SIZE)
            if alpha is not None:
                image.putalpha(alpha if factor == 1 else alpha.resize(SIZE, Image.Resampling.LANCZOS))
            times.append(time.perf_counter() - start)
            if index + 1 < ROUNDS:
                del image, rgb, opened, alpha
        return _summary(times, image, rgb)


def _summary(times, *images):
    return {
        "median_ms": round(1000 * statistics.median(times), 2),
        "peak_mib": peak_mib(),
        "sha256": [hashlib.sha256(image.tobytes()).hexdigest() for image in images],
    }


def compare(rust):
    root = ROOT / "build/acceptance"
    root.mkdir(parents=True, exist_ok=True)
    results = {}
    for case in ("alpha", "protect", "RGB-1", "RGBA-1", "RGB-2", "RGBA-2"):
        pair = results[case] = {}
        paths = ["original", "pillow"]
        if rust and case in ("alpha", "protect"):
            paths.append("rust")
        for which in paths:
            data = subprocess.check_output(
                [sys.executable, "-B", "-X", "utf8", __file__, "--run", case, which], cwd=ROOT,
                env={**os.environ, "PF_DEV_PIXELS": "1" if which == "rust" else "0"},
            )
            pair[which] = json.loads(data)
            if pair[which]["sha256"] != pair["original"]["sha256"]:
                raise ValueError(f"{case} {which} 像素不一致")
        print(case, [(k, v["median_ms"], v["peak_mib"]) for k, v in pair.items()], flush=True)
    (root / "upscale-pixels.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", action="store_true", help="同时测试项目 build/native/pixels.dll")
    parser.add_argument("--run", nargs=2, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run:
        sys.path.insert(0, str(ROOT))
        case, which = args.run
        if case in ("alpha", "protect"):
            print(json.dumps(_frames(which, case == "protect")))
        else:
            mode, factor = case.split("-")
            print(json.dumps(_imagesr(which, mode, int(factor))))
    else:
        compare(args.rust)
