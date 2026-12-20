"""离线核对基础处理的边带识别、缩放、混合批次和 RGBA 回读，可选对照本机构建的像素库。"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

from PIL import Image, ImageDraw
from memory_usage import peak_mib

ROOT = Path(__file__).resolve().parents[2]


def samples():
    w, h = 1920, 1080
    subject = "#8c4745"
    # 同一批混合横竖、有无边带、浅色字幕、透明图。预期框为 x、y、宽、高。
    for name, background, box in [
        ("black", "black", (0, 88, w, h - 164)),
        ("white", "white", (92, 0, w - 222, h)),
        ("frame", "#fdfdfd", (96, 36, w - 192, h - 72)),
    ]:
        img = Image.new("RGB", (w, h), background)
        x, y, cw, ch = box
        img.paste(subject, (x, y, x + cw, y + ch))
        yield name, img, box
    img = Image.new("RGB", (h, w), "white")
    ImageDraw.Draw(img).ellipse((70, 280, 1030, 1700), fill=subject)
    yield "product", img, (0, 0, h, w)
    img = Image.new("RGB", (w, h), "white")
    img.paste(subject, (0, 0, w, h - 100))
    ImageDraw.Draw(img).text((50, 1010), "Copyright", fill="#f8f8f8", font_size=32)
    yield "caption", img, (0, 0, w, h)
    img = Image.new("RGBA", (w, h), (225, 25, 54, 0))
    ImageDraw.Draw(img).ellipse((25, 50, w - 10, h - 100), fill=(20, 180, 210, 160))
    yield "alpha", img, (0, 0, w, h)
    yield "no_edge", Image.new("RGB", (h, w), "#665533"), (0, 0, h, w)


def benchmark(library):
    sys.path.insert(0, str(ROOT))
    from core import geometry, rust_pixels
    from engine.adapters.transparent import load_source

    start = perf_counter()
    if library:
        backend = rust_pixels.RustPixels(library)
        rust_pixels.bundled_pixels = lambda: backend
    startup_ms = round((perf_counter() - start) * 1000, 2)
    rule = geometry.normalize_geometry(dict(enable_crop=True, crop_mode="auto"))
    scale = geometry.normalize_geometry(dict(enable_resize=True, resize_w=960))
    pipeline = dict(rule, enable_resize=True, resize_w=960)
    times = {key: [] for key in ("detect_bars", "detect_keep", "resize_alpha", "resize_opaque",
                                 "read", "apply", "save", "batch")}
    verification = {}
    with TemporaryDirectory() as directory:
        paths = {}
        for name, img, expected in samples():
            path = Path(directory) / (name + ".png")
            img.save(path)
            paths[name] = path, expected
        for name, (path, expected) in paths.items():
            with load_source(path) as src:
                for _ in range(5):
                    start = perf_counter()
                    actual, warning = geometry._crop_box(src, rule)
                    elapsed = (perf_counter() - start) * 1000
                    assert actual == expected, (name, actual, expected)
                    keep = src.size == expected[2:]
                    assert bool(warning) == (keep or name == "frame"), name
                    if name == "frame":
                        assert "复核裁框" in warning
                    times["detect_keep" if keep else "detect_bars"].append(elapsed)
                    if name in ("alpha", "black"):
                        start = perf_counter()
                        out, _ = geometry.apply_geometry(src, scale)
                        times["resize_alpha" if name == "alpha" else "resize_opaque"].append(
                            (perf_counter() - start) * 1000)
                        out.close()

        for _ in range(3):
            batch_start = perf_counter()
            for name, (path, _) in paths.items():
                start = perf_counter()
                with load_source(path) as src:
                    loaded = perf_counter()
                    out, _ = geometry.apply_geometry(src, pipeline)
                    processed = perf_counter()
                    out.save(path.with_suffix(".out.png"))
                    saved = perf_counter()
                    out.close()
                times["read"].append((loaded - start) * 1000)
                times["apply"].append((processed - loaded) * 1000)
                times["save"].append((saved - processed) * 1000)
            times["batch"].append((perf_counter() - batch_start) * 1000)

        for name, (path, box) in paths.items():
            with Image.open(path.with_suffix(".out.png")) as result, load_source(path) as src:
                x, y, w, h = box
                manual = src.crop((x, y, x + w, y + h))
                reference, _ = geometry.apply_geometry(manual, scale)
                assert result.size == reference.size and result.tobytes() == reference.tobytes(), name
                verification[name] = sha256(result.tobytes()).hexdigest()
    return {"startup_ms": startup_ms, "median_ms": {k: round(median(v), 2) for k, v in times.items()},
            "peak_mib": peak_mib(), "pixels": verification}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", type=Path, help="可选，用已在本机构建的像素库对照 NumPy")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(benchmark(args.rust)))
    else:
        signatures = None
        for backend in (["numpy", "rust"] if args.rust else ["numpy"]):
            extra = ["--rust", str(args.rust.resolve(strict=True))] if backend == "rust" else []
            data = json.loads(subprocess.check_output([sys.executable, "-B", __file__, "--worker", *extra], cwd=ROOT))
            actual = data.pop("pixels")
            assert signatures is None or signatures == actual, "Rust 与 NumPy 的成片不同"
            signatures = actual
            print(backend, len(actual), "images checked", json.dumps(data))
