"""离线导出 BEN3 单图网络，生成官方推理结果并用 ONNX Runtime CPU 逐项对照。

使用 runtime/envs/ben3/.venv/Scripts/python.exe -B -X utf8 启动。
onnx、onnxscript 和 onnxruntime 由独立的 build/acceptance/ben3-ort/deps 提供。
二进制样本都是小端连续 float32，输入和蒙版为 NCHW，分数为 N×3。
"""
import argparse
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/acceptance/ben3-ort"
WEIGHTS = ROOT / "models/matting/ben3/ben3.safetensors"
GRAPH = OUT / "ben3.onnx"
SHAPE = (1, 3, 1024, 1024)
sys.path.insert(0, str(OUT / "deps"))
os.environ["HF_HUB_OFFLINE"] = "1"

import numpy as np
import torch
from PIL import Image, ImageOps

from ben3 import BEN3
from smart_matting import samples


class SingleImage(torch.nn.Module):
    """保持原始编码器、注意力和位置编码。输入已按 ImageNet 均值和标准差归一化。"""

    def __init__(self, net):
        super().__init__()
        self.net = net

    def forward(self, normalized):
        logits, scores = self.net(normalized)
        return logits.sigmoid().float(), scores.float()


def export():
    import onnx
    model = BEN3(str(WEIGHTS), device="cpu").eval()
    # 旧 TorchScript 导出器能生成合法图，但此模型的候选蒙版会出现明显偏差。
    torch.onnx.export(
        SingleImage(model.model).eval(), (torch.zeros(SHAPE),), str(GRAPH),
        input_names=["input"], output_names=["masks", "scores"],
        opset_version=18, dynamo=True, external_data=False,
    )
    onnx.checker.check_model(str(GRAPH))
    print(f"已导出 {GRAPH}，大小 {GRAPH.stat().st_size:,} 字节", flush=True)


def write_f32(name, tensor, shape):
    data = tensor.detach().float().cpu().numpy()
    if data.shape != shape or not np.isfinite(data).all():
        raise ValueError(f"{name} 的形状或数值异常 {data.shape}")
    data.astype("<f4", copy=False).tofile(OUT / f"{name}.f32")
    return data


def references():
    # 横竖两种非整倍原图，复用已有的商品、镂空素材，单独走每张图的官方入口。
    fixtures = {"两件商品": ("sample1", (1280, 853)), "真实镂空": ("sample2", (769, 1153))}
    info = {}
    for label, image, _, _ in samples():
        if label in fixtures:
            name, (width, height) = fixtures[label]
            image = ImageOps.pad(image.convert("RGB"), (width, height), color="white")
            image.save(OUT / f"{name}.png")
            info[name] = dict(label=label, width=width, height=height)
    if len(info) != len(fixtures):
        raise ValueError("验收素材缺失")
    model = BEN3(str(WEIGHTS), device="cpu").eval()
    devices = ["cpu", "cuda"] if torch.cuda.is_available() else ["cpu"]
    for device in devices:
        model.to(device)
        for name, row in sorted(info.items()):
            with Image.open(OUT / f"{name}.png") as image:
                batch = model._rgb_arrays_to_tensor([np.asarray(image)])
            if device == "cpu":
                normalized = (batch - model._imagenet_mean) / model._imagenet_std
                write_f32(f"{name}.input", normalized, SHAPE)
            masks, scores = model.predict_hypotheses(batch)
            write_f32(f"{name}.{device}.masks", masks, SHAPE)
            values = write_f32(f"{name}.{device}.scores", scores, (1, 3))
            row[device] = dict(dtype=str(model.fp), scores=values[0].tolist(), choice=int(values.argmax()))
            print(name, device, row[device], flush=True)
    (OUT / "samples.json").write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")


def compare():
    import onnxruntime as ort
    session = ort.InferenceSession(str(GRAPH), providers=["CPUExecutionProvider"])
    signature = [(arg.name, arg.type, tuple(arg.shape)) for arg in session.get_inputs() + session.get_outputs()]
    if signature != [("input", "tensor(float)", SHAPE), ("masks", "tensor(float)", SHAPE),
                     ("scores", "tensor(float)", (1, 3))]:
        raise ValueError(f"模型接口不匹配 {signature}")
    checks = {}
    for name in json.loads((OUT / "samples.json").read_text(encoding="utf-8")):
        data = np.fromfile(OUT / f"{name}.input.f32", dtype="<f4").reshape(SHAPE)
        masks, scores = session.run(["masks", "scores"], {"input": data})
        if not np.isfinite(masks).all() or not np.isfinite(scores).all():
            raise ValueError(f"{name} 存在非有限值")
        expected = np.fromfile(OUT / f"{name}.cpu.masks.f32", dtype="<f4").reshape(SHAPE)
        ref_scores = np.fromfile(OUT / f"{name}.cpu.scores.f32", dtype="<f4").reshape(1, 3)
        diff = np.abs(masks - expected)
        checks[name] = dict(
            choice=int(scores.argmax()), reference_choice=int(ref_scores.argmax()),
            scores=scores[0].tolist(), scores_abs_error=np.abs(scores - ref_scores)[0].tolist(),
            masks=[dict(nonzero=int(np.count_nonzero(d)), max=float(d.max()), mean=float(d.mean()),
                        over_1_255=int(np.count_nonzero(d > 1 / 255))) for d in diff[0]],
        )
        print(name, checks[name], flush=True)
    (OUT / "cpu-check.json").write_text(json.dumps(checks, indent=2), encoding="utf-8")
    # 防止导出结果仅首选相同，其他候选却有明显偏差。此处只检查两张固定样本。
    if any(c["choice"] != c["reference_choice"] or max(c["scores_abs_error"]) > 1e-3
           or any(mask["over_1_255"] for mask in c["masks"]) for c in checks.values()):
        raise ValueError("ONNX CPU 与官方 PyTorch 对照异常，详见 cpu-check.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--step", choices=["export", "references", "compare", "all"], default="all")
    args = parser.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    for action in (export, references, compare):
        if args.step in ("all", action.__name__):
            action()


if __name__ == "__main__":
    main()
