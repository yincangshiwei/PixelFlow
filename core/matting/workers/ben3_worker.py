"""BEN3 公开版。在隔离环境内加载本地权重，不联网获取额外的编码器。"""
from __future__ import annotations

from pathlib import Path

if __package__:
    from .ben_worker import _prepare_rgb, run_worker
    from .pixelflow_checkpoint import require_checkpoint
else:
    from ben_worker import _prepare_rgb, run_worker
    from pixelflow_checkpoint import require_checkpoint


def _load_model(weights_dir: str | None, weights_file: str | None, device: str):
    import torch
    from ben3 import BEN3

    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    elif device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("请求 CUDA，但当前环境 torch.cuda 不可用")

    if weights_file:
        checkpoint = require_checkpoint(weights_file)
    else:
        candidates = [Path(weights_dir) / name for name in ("ben3.safetensors", "ben3.pth")] if weights_dir else []
        checkpoint = next((p for p in candidates if p.is_file() and p.stat().st_size), None)
        if checkpoint is None:
            raise RuntimeError("未找到 ben3.safetensors 或 ben3.pth，请确认权重目录")
    return BEN3(str(checkpoint), device=device), device


def _predict(model, items: list[dict], return_mask: bool) -> list[dict]:
    from PIL import Image

    images = []
    for item in items:
        if not item.get("input") or not item.get("output"):
            raise ValueError("每项需要 input 与 output")
        with Image.open(item["input"]) as image:
            images.append(_prepare_rgb(image))

    # 一次 forward 处理整个批次，按官方评分选取每张图片的最佳遮罩。
    masks = model.predict_masks(images)
    if len(masks) != len(images):
        raise RuntimeError("BEN3 返回的遮罩数量与输入不符")
    results = []
    for item, image, array in zip(items, images, masks):
        mask = Image.fromarray(array)
        if mask.mode != "L" or mask.size != image.size:
            raise RuntimeError("BEN3 返回的遮罩格式或尺寸无效")
        if not return_mask:
            image.putalpha(mask)
        dest = Path(item["output"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        (mask if return_mask else image).save(dest, format="PNG")
        results.append({"ok": True, "size": list(mask.size), "output_kind": "mask" if return_mask else "rgba"})
    return results


def _infer_one(model, input_path, output_path, refine, *, return_mask=False):
    if refine:
        raise ValueError("BEN3 公开版不支持 BEN2 边缘精炼")
    return _predict(model, [{"input": input_path, "output": output_path}], return_mask)[0]


def _infer_batch_masks(model, device, items):
    return {"ok": True, "output_kind": "mask", "batch_size": len(items),
            "items": _predict(model, items, True)}


def main(argv: list[str] | None = None) -> int:
    return run_worker("BEN3", _load_model, _infer_one, _infer_batch_masks, argv)


if __name__ == "__main__":
    raise SystemExit(main())
