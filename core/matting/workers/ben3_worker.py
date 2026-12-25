"""BEN3 公开版。在隔离环境内加载本地权重，不联网获取额外的编码器。"""
from __future__ import annotations

from pathlib import Path

if __package__:
    from . import pixelflow_ben3
    from .ben_worker import _prepare_rgb, run_worker
    from .pixelflow_checkpoint import IncompatibleLayout, assign_weights, empty_parameters, require_checkpoint
    from .pixelflow_device import prepare_device, stage
else:
    import pixelflow_ben3
    from ben_worker import _prepare_rgb, run_worker
    from pixelflow_checkpoint import IncompatibleLayout, assign_weights, empty_parameters, require_checkpoint
    from pixelflow_device import prepare_device, stage


def _load_weights(checkpoint: Path, device: str):
    import ben3

    # 仅适配锁定的公开版。保留原包装器的键名转换、RoPE、设备精度和归一化逻辑。
    package = getattr(ben3, "model", None)
    base = getattr(package, "DPTSegmentation", None)
    if (checkpoint.suffix.lower() == ".safetensors" and getattr(ben3, "__version__", "") == "0.1.0"
            and isinstance(base, type) and getattr(package, "BEN3", None) is ben3.BEN3):
        class InferenceNet(base):
            def __init__(self):
                with empty_parameters():
                    super().__init__()

            def load_state_dict(self, state_dict, strict=True, assign=False):
                if not strict or assign:
                    raise IncompatibleLayout
                return assign_weights(self, state_dict, loader=super().load_state_dict)

        # 独立子进程只构造一个模型。仅在该构造期间替换网络工厂，失败也要恢复。
        package.DPTSegmentation = InferenceNet
        try:
            return ben3.BEN3(str(checkpoint), device=device)
        except IncompatibleLayout:
            pass
        finally:
            package.DPTSegmentation = base
    return ben3.BEN3(str(checkpoint), device=device)


def _load_model(weights_dir: str | None, weights_file: str | None, device: str):
    device = prepare_device(device)

    if weights_file:
        checkpoint = require_checkpoint(weights_file)
    else:
        candidates = [Path(weights_dir) / name for name in ("ben3.safetensors", "ben3.pth")] if weights_dir else []
        checkpoint = next((p for p in candidates if p.is_file() and p.stat().st_size), None)
        if checkpoint is None:
            raise RuntimeError("未找到 ben3.safetensors 或 ben3.pth，请确认权重目录")
    model = _load_weights(checkpoint, device)
    if device == "cpu":
        pixelflow_ben3.track_cpu_decoder(model)
    return model, device


def _choose_mask(masks, scores, guide, native: int) -> int:
    """只用可信证据复核自动选择，前景和背景分别取均值，避免大块留白主导结果。"""
    import numpy as np

    fg, bg = guide == 255, guide == 0
    if min(fg.mean(), bg.mean()) < 0.005:
        return native
    separation = (masks[:, fg].mean(axis=1) - masks[:, bg].mean(axis=1)) / 255
    # 模型输出的是排序 logits。限制先验影响，证据差异不足 3 个百分点时保留原选项。
    quality = separation - 0.1 * np.clip(scores[native] - scores, 0, 1)
    best = int(quality.argmax())
    return best if quality[best] > quality[native] + 0.03 else native


def _guided_masks(model, images, items, decisions, *, fast):
    import numpy as np
    from PIL import Image

    # 与项目锁定版本的 predict_masks 使用相同的输入归一化、双线性采样及 8 位取整。
    batch = model._rgb_arrays_to_tensor([np.asarray(image) for image in images])
    stage("ben3_guided_fast" if fast else "ben3_guided_full", [im.size for im in images])
    if fast:
        candidates, logits = pixelflow_ben3.predict_guided(model, batch)
    else:
        candidates, logits = model.predict_hypotheses(batch)
    masks = []
    for i, image in enumerate(images):
        scores = np.asarray(logits[i].tolist())
        if i == 0:
            # 读取第一组评分已等待 GPU 完成网络计算，不为诊断额外同步。
            stage("ben3_compare")
        native = chosen = int(scores.argmax())
        if path := items[i].get("guide"):
            with Image.open(path) as guide:
                if guide.mode != "L":
                    raise ValueError("BEN3 引导图必须是单通道 L 图")
                # 仅将三张候选缩至证据图大小做对比，最终蒙版从原分辨率候选生成。
                small = model._postprocess_batch_same_size(candidates[i], guide.size[::-1])
                chosen = _choose_mask(small, scores, np.asarray(guide), native)
            decisions[i] = {"native": native, "chosen": chosen}
        masks.append(model._postprocess_one(candidates[i, chosen:chosen + 1], image.size[::-1]))
    return masks


def _predict(model, items: list[dict], return_mask: bool, hypothesis: int | None = None) -> list[dict]:
    from PIL import Image

    stage("ben3_read")
    images = []
    for item in items:
        if not item.get("input") or not item.get("output"):
            raise ValueError("每项需要 input 与 output")
        with Image.open(item["input"]) as image:
            images.append(_prepare_rgb(image))

    # 手动选择优先。混合批次中仅有引导图的图片需要复核，整批仍只推理一次。
    decisions = [{} for _ in items]
    fast = (len(images) == 1 and (hypothesis is None or (type(hypothesis) is int and 0 <= hypothesis <= 2))
            and pixelflow_ben3.supported(model))
    if hypothesis is None and any(item.get("guide") for item in items):
        masks = _guided_masks(model, images, items, decisions, fast=fast)
    elif fast:
        stage("ben3_single_fast", [images[0].size])
        masks = [pixelflow_ben3.predict_one(model, images[0], hypothesis)]
    else:
        stage("ben3_full", [im.size for im in images])
        if hypothesis is None:
            masks = model.predict_masks(images)
        else:
            masks = model.predict_masks(images, hypothesis=hypothesis)
    if len(masks) != len(images):
        raise RuntimeError("BEN3 返回的遮罩数量与输入不符")
    stage("write_mask")
    results = []
    for item, image, array, decision in zip(items, images, masks, decisions):
        mask = Image.fromarray(array)
        if mask.mode != "L" or mask.size != image.size:
            raise RuntimeError("BEN3 返回的遮罩格式或尺寸无效")
        if not return_mask:
            image.putalpha(mask)
        dest = Path(item["output"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        (mask if return_mask else image).save(dest, format="PNG", compress_level=1)
        results.append({"ok": True, "size": list(mask.size),
                        "output_kind": "mask" if return_mask else "rgba", **decision})
    return results


def _infer_one(model, input_path, output_path, refine, *, return_mask=False, hypothesis=None, guide=None):
    if refine:
        raise ValueError("BEN3 公开版不支持 BEN2 边缘精炼")
    item = {"input": input_path, "output": output_path, "guide": guide}
    return _predict(model, [item], return_mask, hypothesis)[0]


def _infer_batch_masks(model, device, items, *, hypothesis=None):
    return {"ok": True, "output_kind": "mask", "batch_size": len(items),
            "items": _predict(model, items, True, hypothesis)}


def main(argv: list[str] | None = None) -> int:
    return run_worker("BEN3", _load_model, _infer_one, _infer_batch_masks, argv)


if __name__ == "__main__":
    raise SystemExit(main())
