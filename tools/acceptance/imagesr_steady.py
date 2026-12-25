"""使用本地 ImageSR 隔离环境验证 W4A8 权重解码，--render 另做单图原模型对照。"""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

from PIL import Image

from ben2 import ROOT, sample

sys.path.insert(0, str(ROOT / "core/upscale"))
import imagesr_worker as worker


def check_decoder(torch, device):
    from comfy_kitchen.backends.eager.w4a8_int8 import _dequant_int4_grouped_to_int8 as original

    # 遍历全部字节对，包括符号位、极值和负零。权重加载时已拒绝非有限尺度。
    bins = torch.arange(256, dtype=torch.int32, device=device)
    data = bins.to(torch.int8).repeat(256, 1)
    scales = bins.to(torch.uint8).view(torch.float8_e4m3fn)[:, None].repeat(1, 32)
    book = torch.arange(-8, 8, dtype=torch.float32, device=device) * 0.125
    baseline = original(data, scales, book, 16)
    result = worker._decode_pairs(torch, data, scales, book)
    if not torch.equal(baseline, result):
        raise ValueError("W4A8 全组合对照失败")


def render(torch, device, folder, quick):
    weights = ROOT / "models/upscale/imagesr/Kandinsky-ImageSR-2.0-W4A8-ConvRot.safetensors"
    pipeline = worker._pipeline_loader()(str(weights.parent), weights, device)
    if device == "cpu":
        pipeline.vae.to(dtype=torch.float32, memory_format=torch.channels_last)
    pipeline.vae.enable_tiling()
    pipeline.vae.tile_sample_min_size = 512
    pipeline.vae.tile_latent_min_size = 64
    source, output = folder / "small.png", folder / "out.png"
    with Image.open(sample(folder)) as image:
        image.resize((256, 192)).save(source)
    task = dict(source=source, output=output, factor=2, creativity=2, size=[512, 384])
    base = None
    times = {"original": [], "optimized": []}
    rows = []
    calls = 0
    original_decode = worker._decode_pairs

    def count_decode(*args):
        nonlocal calls
        calls += 1
        return original_decode(*args)

    modes = {"original": lambda _: nullcontext(), "optimized": worker._w4a8_kernels}
    sequence = (False, True) if quick else (False, True, True, False, False, True, True, False)
    for i, fast in enumerate(sequence):
        calls = 0
        label = "optimized" if fast else "original"
        with patch.object(worker, "_w4a8_kernels", modes[label]), \
             patch.object(worker, "_decode_pairs", count_decode):
            if device == "cuda":
                torch.cuda.synchronize()
                torch.cuda.reset_peak_memory_stats()
            start = perf_counter()
            worker._render(torch, pipeline, device, task)
            if device == "cuda":
                torch.cuda.synchronize()
            seconds = round(perf_counter() - start, 4)
            if calls != (300 if fast else 0):
                raise ValueError("未使用指定的解码路径")
            vram = round(torch.cuda.max_memory_allocated() / 2**20) if device == "cuda" else None
            rows.append(dict(path=label, seconds=seconds, calls=calls, peak_vram_mib=vram))
            print(rows[-1], flush=True)
            if i >= 2:
                times[label].append(seconds)
        with Image.open(output) as result:
            pixels = result.tobytes()
            if base is None:
                base = pixels
            if result.mode != "RGB" or result.size != (512, 384) or pixels != base:
                raise ValueError("ImageSR 输出像素发生变化")
    return dict(device=device, rows=rows, rgb_equal=True,
                warm_median_s={key: median(values) for key, values in times.items() if values})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("cpu", "cuda"), required=True)
    parser.add_argument("--render", action="store_true")
    parser.add_argument("--quick", action="store_true", help="两条路径各执行一次，仅验证成品像素")
    args = parser.parse_args()
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    torch, device = worker._init_torch(args.device)
    check_decoder(torch, device)
    print(device, "65536 pairs OK", flush=True)
    if args.render or args.quick:
        root = ROOT / "build/acceptance"
        root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=root) as folder:
            report = render(torch, device, Path(folder), args.quick)
        path = root / f"imagesr-steady-{device}{'-quick' if args.quick else ''}.json"
        path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(path, report["warm_median_s"])


if __name__ == "__main__":
    main()
