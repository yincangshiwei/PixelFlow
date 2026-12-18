#!/usr/bin/env python3
"""
BEN2 抠图子进程入口 —— 在模型独立 uv 环境中运行。

用法（单次）:
  python ben2_worker.py --input in.png --output out.png [--device auto|cpu|cuda]
                        [--refine] [--return-mask] --weights-dir DIR [--weights-file FILE]

用法（常驻，批量复用模型）:
  python ben2_worker.py --serve [--device auto|cpu|cuda]
                        --weights-dir DIR [--weights-file FILE]
  启动后先输出一行 JSON:
    {"ok":true,"event":"ready","device":"...","vram_gb":8.0,"recommend_batch":2}
  随后从 stdin 逐行读 JSON 请求，每请求回一行 JSON：
    {"cmd":"ping"}
    {"cmd":"infer","input":"...","output":"...","refine":false,"return_mask":true}
    {"cmd":"infer_batch","return_mask":true,"items":[{"input":"...","output":"..."}, ...]}
    {"cmd":"shutdown"}

输出约定:
  - 业务状态只写 stdout（一行一个 JSON）
  - 诊断信息可写 stderr
  - return_mask=true 时 output 为单通道 L 遮罩 PNG（尺寸=输入图）
  - return_mask=false 时 output 为 RGBA 前景 PNG（兼容旧路径）
  - infer_batch 仅支持非 refine + return_mask（真 tensor batch）
"""
from __future__ import annotations

from pathlib import Path

if __package__:
    from .ben_worker import _is_oom, _prepare_rgb, run_worker
    from .pixelflow_checkpoint import load_checkpoint, require_checkpoint
else:  # 使用模型独立环境直接运行本脚本
    from ben_worker import _is_oom, _prepare_rgb, run_worker
    from pixelflow_checkpoint import load_checkpoint, require_checkpoint


def _load_model(weights_dir: str | None, weights_file: str | None, device: str):
    import torch
    from ben2 import BEN_Base

    if device == "auto":
        device = "cuda" if torch.cuda.is_available() else "cpu"
    elif device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError("请求 CUDA，但当前环境 torch.cuda 不可用")

    wdir = Path(weights_dir) if weights_dir else None
    wfile = require_checkpoint(weights_file) if weights_file else None
    if wfile is None and wdir and wdir.is_dir():
        for name in ("model.safetensors", "BEN2_Base.pth", "pytorch_model.bin"):
            p = wdir / name
            if p.is_file() and p.stat().st_size:
                wfile = p
                break

    if wfile is None:
        raise RuntimeError(
            "未找到可用权重（需要 model.safetensors 或 BEN2_Base.pth）"
        )

    # 目录形式的 from_pretrained 固定读取 model.safetensors。仅在确实选中它时使用。
    if wfile.suffix.lower() in (".pth", ".pt"):
        model = BEN_Base()
        model.loadcheckpoints(str(wfile))
    elif wfile.name == "model.safetensors":
        model = BEN_Base.from_pretrained(str(wfile.parent))
    else:
        model = load_checkpoint(BEN_Base(), wfile)

    model.to(device).eval()
    # 固定 1024 输入，有利于 cuDNN 选算法
    try:
        if device == "cuda":
            torch.backends.cudnn.benchmark = True
    except Exception:
        pass
    return model, device


def _extract_mask_from_rgba(result):
    """从 BEN2 RGBA 结果取出 Alpha 作为 L 遮罩。"""
    if result.mode == "RGBA":
        return result.split()[-1]
    if result.mode == "L":
        return result
    if result.mode == "LA":
        return result.split()[-1]
    return result.convert("L")


def _infer_one(
    model,
    input_path: str,
    output_path: str,
    refine: bool,
    *,
    return_mask: bool = False,
) -> dict:
    from PIL import Image

    img = Image.open(input_path)
    work = _prepare_rgb(img)

    # 边缘精炼会改 RGB，必须走完整 RGBA；mask-only 仅用于非 refine
    use_mask = bool(return_mask) and not bool(refine)
    result = model.inference(work, refine_foreground=bool(refine))

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    if use_mask:
        mask = _extract_mask_from_rgba(result)
        if mask.mode != "L":
            mask = mask.convert("L")
        mask.save(str(out), format="PNG")
        return {
            "ok": True,
            "size": list(mask.size),
            "output_kind": "mask",
        }

    if result.mode != "RGBA":
        result = result.convert("RGBA")
    result.save(str(out), format="PNG")
    return {
        "ok": True,
        "size": list(result.size),
        "output_kind": "rgba",
    }


def _infer_batch_masks(model, device: str, items: list[dict]) -> dict:
    """
    真 tensor batch：stack → 一次 forward → 逐张写 mask。
    items: [{"input": path, "output": path}, ...]
    输入图建议已是 1024×1024（主进程阶段1预缩放）；否则此处再对齐。
    """
    import torch
    from PIL import Image
    from ben2.modeling_ben2 import (
        img_transform,
        img_transform32,
        postprocess_image,
        set_random_seed,
    )

    if not items:
        raise ValueError("infer_batch items 为空")

    set_random_seed(9)

    pil_rgbs = []
    sizes = []  # (w, h) 磁盘输入尺寸，mask 按此输出（主进程再放大到原图）
    out_paths = []
    for it in items:
        inp = it.get("input") or ""
        outp = it.get("output") or ""
        if not inp or not outp:
            raise ValueError("infer_batch 每项需要 input 与 output")
        img = Image.open(str(inp))
        work = _prepare_rgb(img)
        w, h = work.size
        # 与 BEN2 rgb_loader 一致：固定 1024×1024
        if (w, h) != (1024, 1024):
            work_net = work.resize((1024, 1024), resample=Image.LANCZOS)
        else:
            work_net = work
        pil_rgbs.append(work_net)
        sizes.append((w, h))
        out_paths.append(Path(str(outp)))

    use_fp16 = device == "cuda" and torch.cuda.is_available()
    tfm = img_transform if use_fp16 else img_transform32
    tensors = [tfm(im) for im in pil_rgbs]
    batch = torch.stack(tensors, dim=0).to(next(model.parameters()).device)

    try:
        with torch.inference_mode():
            res = model.forward(batch)
    except Exception as e:
        if _is_oom(e):
            try:
                if device == "cuda":
                    torch.cuda.empty_cache()
            except Exception:
                pass
            raise RuntimeError(f"CUDA OOM during batch forward (batch={len(items)}): {e}") from e
        raise

    # res: (B, 1, H, W) 或 (B, H, W)
    if res.dim() == 3:
        res = res.unsqueeze(1)

    results_meta = []
    for i, out in enumerate(out_paths):
        # sizes 为 PIL (width, height)
        width, height = sizes[i]
        # BEN2 单张路径：rgb_loader 把 size 拆成 h,w=image.size（实为宽、高），
        # 再 postprocess_image(..., im_size=[w,h]) → 即 PyTorch 的 (H,W)=(height,width)
        one = res[i : i + 1]
        alpha = postprocess_image(one, im_size=[height, width])
        mask = Image.fromarray(alpha).convert("L")
        if mask.size != (width, height):
            mask = mask.resize((width, height), resample=Image.BILINEAR)
        out.parent.mkdir(parents=True, exist_ok=True)
        mask.save(str(out), format="PNG")
        results_meta.append(
            {"ok": True, "size": [width, height], "output_kind": "mask"}
        )

    return {
        "ok": True,
        "output_kind": "mask",
        "batch_size": len(items),
        "items": results_meta,
    }


def main(argv: list[str] | None = None) -> int:
    return run_worker("BEN2", _load_model, _infer_one, _infer_batch_masks, argv)


if __name__ == "__main__":
    raise SystemExit(main())
