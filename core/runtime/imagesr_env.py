"""ImageSR W4A8 独立运行环境。由维护进程负责备份、取消和回滚。"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from core.diagnostics import describe_error
from core.runtime import sources
from core.runtime.model_download import download_file
from core.runtime.env_manager import (
    _probe_python, _run, _strip_ansi, _venv_abi,
    get_runtime_manager, plan_torch_install,
)

MODEL = "imagesr"
WHEEL = "kandinsky_image_sr-1.1.3-py3-none-any.whl"
WHEEL_HASH = "66c7d37073bde8d42896255f433cdb63338d456084bb285d9dab2b677fbf796f"
DEPENDENCIES = {
    "comfy-kitchen": "0.2.44",
    "diffusers": "0.43.0",
    "transformers": "5.24.1",
}
PYTHON = (3, 12)
WORKER = Path(__file__).parents[1] / "upscale" / "imagesr_worker.py"


def _python(rt):
    py = rt.model_python(MODEL)
    info = py and _probe_python(py, use_cache=False)
    if not info or not info.is_64bit or info.version_tuple != PYTHON:
        raise RuntimeError("ImageSR 需要独立的 64 位 Python 3.12 环境，请先安装或修复。")
    return str(py)


_PROBE = r"""
import json
import sys
from importlib.metadata import version
from runpy import run_path
import torch
for pkg, expected in json.loads(sys.argv[2]).items():
    actual = version(pkg)
    if actual != expected:
        raise RuntimeError(f"{pkg} 需要 {expected}，当前为 {actual}")
from comfy_kitchen.tensor import AsymW4A8Int8Layout, QuantizedTensor
from kandinsky_image_sr.quantization import load_quantized_pipeline

worker = run_path(sys.argv[1])
errors = {}
try:
    worker["_check_cuda"](torch)
except Exception as exc:
    errors["cuda"] = str(exc)[:300] or type(exc).__name__
try:
    from comfy_kitchen.backends.eager.w4a8_int8 import w4a8_int8_linear
    with torch.inference_mode(), worker["_cpu_kernels"](torch), torch.autocast("cpu", dtype=torch.bfloat16):
        # 每个字节为 0x11，两个 4 位权重都指向值为 1 的码本项。
        result = w4a8_int8_linear(
            torch.ones((4, 256), dtype=torch.bfloat16), torch.full((4, 128), 17, dtype=torch.int8),
            torch.ones((4, 16)), torch.ones(4), codebook=torch.arange(16, dtype=torch.float32),
        )
        if result.shape != (4, 4) or not (result == 256).all().item():
            raise RuntimeError("CPU W4A8 矩阵计算结果异常")
except Exception as exc:
    errors["cpu"] = str(exc)[:300] or type(exc).__name__
print("PF_IMAGESR=" + json.dumps({"torch": str(torch.__version__), "errors": errors}))
"""


def _check_device(device):
    if device not in ("auto", "cpu", "cuda"):
        raise ValueError("ImageSR 仅支持自动、CPU 或 CUDA")


def verify(progress, device="auto"):
    """在隔离环境中分别试算 CPU 和 CUDA，保留两种能力供后续切换。"""
    _check_device(device)
    py = _python(get_runtime_manager())
    progress(MODEL, 88, "验证 ImageSR 依赖、CPU W4A8 和 CUDA BF16 运算…")
    versions = {**DEPENDENCIES, "kandinsky-image-sr": "1.1.3"}
    result = _run(
        [py, "-I", "-B", "-X", "utf8", "-c", _PROBE, str(WORKER), json.dumps(versions)], timeout=180,
        env={"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"},
    )
    if result.returncode:
        detail = _strip_ansi(result.stderr or result.stdout or "")[-1500:]
        raise RuntimeError(f"ImageSR 环境验证失败。\n{detail}")
    line = next((s for s in result.stdout.splitlines() if s.startswith("PF_IMAGESR=")), "")
    try:
        report = json.loads(line.removeprefix("PF_IMAGESR="))
        errors = report["errors"]
        if not isinstance(errors, dict) or not isinstance(report["torch"], str):
            raise ValueError()
    except (ValueError, TypeError, KeyError) as exc:
        raise RuntimeError("ImageSR 未返回有效的设备校验结果，请修复依赖。") from exc
    detail = " · ".join(f"{key.upper()} 不可用（{reason}）" for key, reason in errors.items())
    if device in errors or ("cpu" in errors and "cuda" in errors):
        raise RuntimeError(f"ImageSR 环境验证失败。{detail}")
    available = "、".join(label for key, label in (("cuda", "CUDA BF16"), ("cpu", "CPU")) if key not in errors)
    progress(MODEL, 94, f"ImageSR 验证通过 · torch {report['torch']} · 可用设备 {available}"
             + (" · " + detail if detail else ""))
    return {"cpu": "cpu" not in errors, "cuda": "cuda" not in errors, "torch": report["torch"]}


def _install_plan(device, progress):
    plan = plan_torch_install(force_detect=True, device=device)
    reason = ""
    if not plan.driver_ok or plan.flavor != "cuda":
        reason = plan.driver_hint or plan.reason or "未检测到可用的 NVIDIA 显卡"
    elif os.environ.get("CUDA_VISIBLE_DEVICES", "0").strip() in ("", "-1"):
        reason = "CUDA_VISIBLE_DEVICES 已禁用显卡"
    elif not plan.nvidia or plan.nvidia.compute_major < 8:
        reason = "ImageSR 的 GPU 模式需要原生 BF16（计算能力 8.0 及以上）"
    if reason:
        if device == "cuda":
            raise RuntimeError(f"{reason}。请检查显卡驱动或选择自动、CPU。")
        progress(MODEL, 9, f"{reason}，ImageSR 将使用 CPU")
        return plan if plan.flavor == "cpu" else plan_torch_install(device="cpu")
    if plan.cuda_tag == "cu121":
        # 官方 cu121 最新 PyTorch 为 2.5.1。cu118 索引仍提供 2.7.1。
        plan.cuda_tag = "cu118"
        plan.index_url = "https://download.pytorch.org/whl/cu118"
    return plan


def _existing_torch(rt, py):
    """CUDA 构建即使无法使用显卡，也可以在 CPU 上执行 ImageSR。"""
    current = rt.probe_torch_build(py)
    version = current.get("version", "")
    match = re.match(r"^(\d+)\.(\d+)", version)
    if match and tuple(map(int, match.groups())) >= (2, 6):
        return current
    return {}


def _ensure_torch(rt, uv, py, plan, root, progress, device):
    if plan.flavor == "cpu":
        current = _existing_torch(rt, py)
        if current:
            progress(MODEL, 46, f"CPU 模式复用 PyTorch {current['version']}")
            return ["torch==" + current["version"]]
    # 官方包要求 torch >= 2.6。cu126 使用本项目实测组合，无需 torchvision。
    torch = "torch==2.13.0+cu126" if plan.cuda_tag == "cu126" else "torch>=2.6"
    try:
        return rt.ensure_torch(
            uv_path=uv.path, python_exe=py, torch_pkgs=[torch], plan=plan,
            cwd=root, progress=progress, model_id=MODEL,
        )
    except RuntimeError:
        # 安装前的驱动检测可能通过，但实际 CUDA 运算失败。仅复用已就位的同版包。
        if device != "auto" or plan.flavor != "cuda":
            raise
        current = _existing_torch(rt, py)
        if (current.get("build") != "cuda" or current.get("cuda_available")
                or "cu" + current.get("cuda_version", "").replace(".", "") != plan.cuda_tag
                or ("==" in torch and torch != "torch==" + current["version"])):
            raise
        progress(MODEL, 46, f"CUDA 运算未通过，使用 CPU 复用 PyTorch {current['version']}")
        return ["torch==" + current["version"]]


def install(progress, device="auto"):
    """按设备偏好选择安装源，自动模式优先兼容原生 BF16 的 NVIDIA 显卡。"""
    _check_device(device)
    rt = get_runtime_manager()
    progress(MODEL, 6, "检查 ImageSR 的推理设备、驱动和 uv…")
    plan = _install_plan(device, progress)
    if sys.platform == "win32":
        vc = rt.get_vc_redist(force=True)
        if vc.applicable and not vc.ok:
            raise RuntimeError(f"{vc.detail}。{vc.fix_hint}")
    uv = rt.resolve_uv(force=True)
    if not uv.found:
        raise RuntimeError("请先在开发环境中安装 uv")
    root = rt.model_env_dir(MODEL)
    root.mkdir(parents=True, exist_ok=True)
    venv = rt.model_venv_dir(MODEL)
    abi = _venv_abi(venv)
    if abi and abi != PYTHON:
        raise RuntimeError("已有 ImageSR 环境使用其他 Python 版本，请重建为 3.12。")
    base = rt.resolve_base_python(min_ver=PYTHON, max_ver=PYTHON)
    progress(MODEL, 15, "配置独立的 Python 3.12 环境…")
    result = sources.create_venv(
        _run, [uv.path, "venv", "--allow-existing", "--python", base.path if base else "3.12", str(venv)],
        timeout=300, cwd=root, progress=progress, model=MODEL, percent=15,
    )
    if result.returncode:
        raise RuntimeError(describe_error(_strip_ansi(result.stderr or result.stdout), path=venv,
                                          action="创建 ImageSR 环境失败"))
    py = _python(rt)
    pins = _ensure_torch(rt, uv, py, plan, root, progress, device)
    progress(MODEL, 52, "安装 ImageSR 与 W4A8 量化依赖…")
    wheel = root / "packages" / WHEEL
    download_file(wheel, sources.imagesr_sources("python/"+WHEEL), 23416, WHEEL_HASH,
                  lambda message, count: progress(MODEL, 53, "ImageSR 安装包 · "+message))
    result = sources.install_dependencies(
        _run, [uv.path, "pip", "install", "--python", py], cwd=root,
        index_args=rt.pip_index_args(), model=MODEL, progress=progress,
        packages=[*pins, str(wheel), *(f"{pkg}=={version}" for pkg, version in DEPENDENCIES.items())],
    )
    if result.returncode:
        detail = _strip_ansi(result.stderr or result.stdout or "")
        raise RuntimeError(describe_error(detail, path=root, action="ImageSR 依赖安装失败"))
    return verify(progress, device)
