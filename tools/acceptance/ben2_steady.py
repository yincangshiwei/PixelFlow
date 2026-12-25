"""在 BEN2 环境内，用同一份驻留权重交替对照单图请求。建议加 -I -B。

runtime/envs/ben2/.venv/Scripts/python.exe -I -B -X utf8 tools/acceptance/ben2_steady.py --device cuda
"""
import argparse
import json
import os
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter
from unittest.mock import patch

from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / "build/acceptance"
# 相邻的 ben2.py 是验收工具，不能代替模型环境中的 ben2 包。
sys.path[:] = [p for p in sys.path if Path(p).resolve() != Path(__file__).resolve().parent]
sys.path.insert(0, str(ROOT / "core/matting/workers"))
import ben2_worker as worker


def original(model, source, target, refine):
    # 冻结上一版单图入口针对 RGB 样本的处理顺序，用两条路径共享同一个模型实例。
    with Image.open(source) as image:
        query = image.convert("RGB")
    result = model.inference(query, refine_foreground=refine)
    if not refine:
        result = result.split()[-1]
    target.parent.mkdir(parents=True, exist_ok=True)
    result.save(target, format="PNG")


def compare(model, source, target, device, refine, rounds):
    import torch

    times = {"original": [], "current": []}
    peak = {"original": [], "current": []}
    reference = None
    reference_logits = None
    # 各预热一次。每轮颠倒顺序，避免固定把热机收益记在优化路径上。
    for i in range(rounds + 1):
        for name in (list(times) if i % 2 == 0 else reversed(times)):
            current = name == "current"
            hooks = worker._skip_unused_averages(model) if current else ()
            if current and len(hooks) != 16:
                raise RuntimeError("未启用锁定版本的 BEN2 注意力优化")
            try:
                if device == "cuda":
                    torch.cuda.synchronize()
                    torch.cuda.reset_peak_memory_stats()
                # 保留最终卷积的原始输出，在计时结束后核对，避免量化为 8 位时掩盖细微差异。
                raw = []
                with model.output.register_forward_hook(lambda mod, inp, out: raw.append(out)):
                    start = perf_counter()
                    if current:
                        worker._infer_one(model, str(source), str(target), refine, return_mask=not refine)
                    else:
                        original(model, source, target, refine)
                    if device == "cuda":
                        torch.cuda.synchronize()
                    elapsed = perf_counter() - start
                if i:
                    times[name].append(round(elapsed, 6))
                    if device == "cuda":
                        peak[name].append(round(torch.cuda.max_memory_allocated() / 2**20, 1))
            finally:
                for hook in hooks:
                    hook.remove()

            logits = raw.pop().detach().cpu()
            if reference_logits is None:
                reference_logits = logits
            if raw or not torch.equal(logits, reference_logits):
                raise ValueError(f"{name} 第 {i} 轮最终卷积结果不同")
            with Image.open(target) as image:
                expected = "RGBA" if refine else "L"
                if image.mode != expected or image.size != (1024, 1024):
                    raise ValueError(f"输出格式不符 {image.mode} {image.size}")
                pixels = image.tobytes()
                if reference is None:
                    reference = pixels
                if pixels != reference:
                    raise ValueError(f"{name} 第 {i} 轮与原始输出逐像素不一致")
            print(device, name, i, round(elapsed, 4), flush=True)
    return dict(seconds=times, median_s={k: median(v) for k, v in times.items()},
                peak_allocated_mib=peak, logits_equal=True, pixels_equal=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["cpu", "cuda"], required=True)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--refine", action="store_true")
    args = parser.parse_args()
    if args.rounds < 1:
        parser.error("至少需要一轮对照")
    os.environ["HF_HUB_OFFLINE"] = "1"
    if args.device == "cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    checkpoint = ROOT / "models/matting/ben2/model.safetensors"
    with patch.object(worker, "_skip_unused_averages", return_value=()):
        model, device = worker._load_model(None, str(checkpoint), args.device)
    WORK.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as folder:
        source = Path(folder) / "source.png"
        sample = Image.new("RGB", (1024, 1024), "#f5f5f0")
        draw = ImageDraw.Draw(sample)
        draw.ellipse((120, 820, 904, 907), fill="#ddddda")
        draw.rounded_rectangle((232, 171, 790, 875), 72, fill="#3087a4")
        draw.ellipse((337, 235, 683, 581), fill="#f5f5f0", outline="#fffffa", width=4)
        sample.save(source)
        report = compare(model, source, Path(folder) / "result.png", device, args.refine, args.rounds)
    report.update(device=device, refine=args.refine, rounds=args.rounds)
    name = f"ben2-steady-{device}" + ("-refine" if args.refine else "")
    (WORK / f"{name}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(report, flush=True)


if __name__ == "__main__":
    main()
