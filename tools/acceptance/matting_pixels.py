"""独立进程对照透明裁边、内部保护及蒙版。只使用合成图，不加载模型。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import subprocess
import sys
from time import perf_counter

from PIL import Image

from kernels import ROOT, case
from memory_usage import peak_mib


CASES = ("mask-620", "mask-4k", "protect-620", "protect-4k", "subjects", "hair", "edge", "dense")


def measure(label, library):
    sys.path.insert(0, str(ROOT))
    from core import image_processor, rust_pixels
    from core.matting.interior import _interior_mask, protect_interior

    backend = rust_pixels.RustPixels(library) if library else None
    rust_pixels.bundled_pixels = lambda: backend
    size = (620, 620) if label.endswith("-620") else (3840, 2160)
    if label == "dense":
        size = (1024, 768)
    image = case("subjects" if "-" in label else label, size)
    if label.startswith("protect"):
        source = Image.new("RGBA", size, (240, 135, 11, 190))
    elif label.startswith("mask"):
        alpha = image.getchannel("A")

    def run():
        if label.startswith("protect"):
            return protect_interior(source, image), None
        if label.startswith("mask"):
            return _interior_mask(alpha), None
        return image_processor.trim_transparent(image)

    run()[0].close()
    elapsed = []
    for i in range(5):
        start = perf_counter()
        out, box = run()
        elapsed.append((perf_counter() - start) * 1000)
        if i != 4:
            out.close()
    # 在摘要所需的额外拷贝前读取峰值，计时包含 Pillow 与数组间的转换。
    return dict(ms=round(median(elapsed), 2), peak_mib=peak_mib(), box=box,
                mode=out.mode, size=out.size, sha256=sha256(out.tobytes()).hexdigest())


def compare(library):
    results = {}
    print("case           Python ms   Rust ms    Python MiB   Rust MiB    pixels")
    for label in CASES:
        cmd = [sys.executable, "-B", "-X", "utf8", __file__, "--run", label]
        baseline = json.loads(subprocess.check_output(cmd, cwd=ROOT))
        native = json.loads(subprocess.check_output([*cmd, "--rust", str(library.resolve())], cwd=ROOT))
        results[label] = {"python": baseline, "rust": native}
        if any(baseline[key] != native[key] for key in ("box", "mode", "size", "sha256")):
            raise ValueError(f"{label} 裁框或像素不一致，{baseline} / {native}")
        print(f"{label:14s} {baseline['ms']:9.2f} {native['ms']:9.2f}"
              f" {baseline['peak_mib']:13.1f} {native['peak_mib']:10.1f}    OK", flush=True)
    folder = ROOT / "build/acceptance"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "matting-pixels.json").write_text(json.dumps(results, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rust", type=Path, help="已编译的 PixelFlow 本地像素库")
    parser.add_argument("--run", choices=CASES, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.run:
        print(json.dumps(measure(args.run, args.rust)))
    elif args.rust:
        compare(args.rust)
    else:
        parser.error("请用 --rust 指定本地像素库")
