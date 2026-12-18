"""BEN2 / BEN3 共用的单次与常驻推理协议。在模型隔离环境中运行。"""
from __future__ import annotations

import argparse
import json
import sys
import traceback


def _device_meta(device: str) -> dict:
    """ready 时附带显存与建议 batch，供主进程自适应。"""
    meta = {"device": device, "vram_gb": 0.0, "recommend_batch": 1}
    if device != "cuda":
        return meta
    try:
        import torch

        if not torch.cuda.is_available():
            return meta
        props = torch.cuda.get_device_properties(0)
        vram = float(props.total_memory) / (1024 ** 3)
        meta["vram_gb"] = round(vram, 2)
        # 与主进程 recommend 规则对齐（保守）
        if vram < 4.0:
            meta["recommend_batch"] = 1
        elif vram < 8.0:
            meta["recommend_batch"] = 2
        else:
            meta["recommend_batch"] = 3
    except Exception:
        pass
    return meta


def _emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _prepare_rgb(img):
    from PIL import Image

    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    return img.convert("RGB")


def _is_oom(exc: BaseException) -> bool:
    msg = f"{type(exc).__name__}: {exc}".lower()
    keys = (
        "out of memory",
        "cuda out of memory",
        "oom",
        "cublas_status_alloc_failed",
        "cudnn_status_alloc_failed",
        "hip out of memory",
    )
    return any(k in msg for k in keys)


def _serve(model, device, infer_one, infer_batch_masks):
    meta = _device_meta(device)
    _emit({"ok": True, "event": "ready", **meta})
    for raw in sys.stdin:
        if not raw.strip():
            continue
        try:
            req = json.loads(raw)
            if not isinstance(req, dict):
                raise ValueError("请求必须是 JSON 对象")
            cmd = str(req.get("cmd") or "").lower()
            if cmd in ("shutdown", "exit", "quit"):
                _emit({"ok": True, "event": "bye"})
                return 0
            if cmd == "ping":
                _emit({"ok": True, "event": "pong", **meta})
                continue
            if cmd == "infer_batch":
                items = req.get("items")
                if req.get("refine") or not req.get("return_mask", True):
                    raise ValueError("infer_batch 仅支持非精炼的遮罩输出")
                if not isinstance(items, list) or not items:
                    raise ValueError("infer_batch 需要非空 items")
                result = infer_batch_masks(model, device, items)
            elif cmd == "infer":
                if not req.get("input") or not req.get("output"):
                    raise ValueError("infer 需要 input 与 output 路径")
                result = infer_one(model, str(req["input"]), str(req["output"]),
                                   bool(req.get("refine")), return_mask=bool(req.get("return_mask")))
            else:
                raise ValueError(f"未知命令: {cmd or '(空)'}")
            _emit({**result, "device": device})
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            _emit({"ok": False, "error": str(exc), "oom": _is_oom(exc)})
    return 0


def run_worker(name, load_model, infer_one, infer_batch_masks, argv=None) -> int:
    parser = argparse.ArgumentParser(description=f"{name} matting worker")
    parser.add_argument("--serve", action="store_true", help="常驻模式：stdin JSON 协议")
    parser.add_argument("--input", default="")
    parser.add_argument("--output", default="")
    parser.add_argument("--device", default="auto", choices=["auto", "cpu", "cuda"])
    parser.add_argument("--refine", action="store_true")
    parser.add_argument(
        "--return-mask",
        action="store_true",
        help="仅输出单通道 mask PNG（非 refine 时有效）",
    )
    parser.add_argument("--weights-dir", default="")
    parser.add_argument("--weights-file", default="")
    args = parser.parse_args(argv)

    if not args.serve and (not args.input or not args.output):
        parser.error("单次模式需要 --input 与 --output；批量请使用 --serve")
    try:
        model, device = load_model(args.weights_dir or None, args.weights_file or None, args.device)
        if args.serve:
            return _serve(model, device, infer_one, infer_batch_masks)
        result = infer_one(model, args.input, args.output, args.refine, return_mask=args.return_mask)
        _emit({**result, **_device_meta(device)})
        return 0
    except Exception as exc:
        traceback.print_exc(file=sys.stderr)
        error = {"ok": False, "error": str(exc), "oom": _is_oom(exc)}
        if args.serve:
            error["event"] = "ready"
        _emit(error)
        return 1
