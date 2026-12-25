"""在模型进程内验证推理设备和读取显存。主程序不加载 torch。"""

import os
import re
import sys
import json

_MIB = 1024 ** 2


def stage(name, sizes=None):
    """仅向启用诊断的内部客户端报告阶段，不将第三方库的输出混入协议。"""
    if os.environ.get("PF_MATTING_TRACE") == "1":
        packet = {"event": "matting_stage", "stage": name, "pid": os.getpid()}
        if sizes is not None:
            packet["sizes"] = sizes
        print(json.dumps(packet, separators=(",", ":")), flush=True)


def runtime_info(device):
    if os.environ.get("PF_MATTING_TRACE") != "1":
        return {}
    # 只读已加载的依赖。显式 CPU 路径不得因此初始化 CUDA。
    info = {"python": sys.version.split()[0]}
    try:
        for package in ("torch", "transformers", "ben3", "ben2"):
            if version := getattr(sys.modules.get(package), "__version__", None):
                info[package] = str(version)[:64]
        torch = sys.modules["torch"]
        info["threads"] = torch.get_num_threads()
        info["interop_threads"] = torch.get_num_interop_threads()
        info["cuda_build"] = torch.version.cuda
        if device == "cuda":
            info["gpu"] = torch.cuda.get_device_name()
    except Exception:
        pass
    return {"runtime": info, "worker_pid": os.getpid()}

# 兼容 CUDA、HIP 错误和 PyTorch OutOfMemoryError。路径中的 room、zoom 等不能触发降批。
_OOM = re.compile(r"\boom\b|out\s*of\s*memory|cu(?:blas|dnn)_status_alloc_failed", re.ASCII | re.IGNORECASE)


def error_looks_oom(text: str) -> bool:
    return bool(_OOM.search(text or ""))


def is_oom(exc: BaseException) -> bool:
    return error_looks_oom(f"{type(exc).__name__}: {exc}")


class CudaProbeError(RuntimeError):
    """仅在读权重前的设备验证失败时触发，供自动模式安全重试。"""


def worker_error(exc: BaseException) -> dict:
    detail = f"ImportError: {exc}" if isinstance(exc, ImportError) else str(exc)
    message = {"ok": False, "error": detail, "oom": is_oom(exc)}
    if isinstance(exc, CudaProbeError):
        message["cuda_probe_failed"] = True
    return message


def prepare_device(device: str) -> str:
    """在即将加载权重的进程中导入依赖，后续导入直接使用 Python 模块缓存。"""
    for name in os.environ.get("PF_MATTING_IMPORTS", "").split(","):
        if name:
            try:
                __import__(name)
            except Exception as exc:
                raise ImportError(f"导入 {name} 失败（{type(exc).__name__}）：{exc}") from exc
    if device == "cpu":
        return "cpu"

    import torch

    try:
        if not torch.cuda.is_available():
            if device == "auto":
                return "cpu"
            raise RuntimeError("请求 CUDA，但当前环境 torch.cuda 不可用")
        # 和环境校验执行相同的微型算子。能枚举显卡不代表内核可用。
        if (torch.ones(2, device="cuda") + 1).sum().item() != 4:
            raise RuntimeError("CUDA 计算结果异常")
    except Exception as exc:
        raise CudaProbeError(f"CUDA 运算验证失败（{type(exc).__name__}）：{exc}") from exc
    return "cuda"


def device_meta(device: str, *, rmbg: bool = False) -> dict:
    """按本次采样给出保守的批量上限。无法可靠探测时逐张执行。"""
    meta = {"device": device, "vram_gb": 0.0, "recommend_batch": 1}
    if device != "cuda":
        return meta
    try:
        import torch

        if not torch.cuda.is_available():
            return meta
        gpu = torch.cuda.current_device()
        total = torch.cuda.get_device_properties(gpu).total_memory
        meta["vram_gb"] = round(total / 1024**3, 2)
        free, _ = torch.cuda.mem_get_info(gpu)
        reserved = torch.cuda.memory_reserved(gpu)
        allocated = torch.cuda.memory_allocated(gpu)
        if not (0 <= free <= total and 0 <= allocated <= reserved <= total):
            return meta
        # 缓存只计入未使用部分的 3/4，为碎片及其他程序留出空间。
        cached = reserved - allocated
        available = min(total - allocated, free + cached * 3 // 4)
        # 按固定 1024 方图估算模型开销。保留至少 512 MiB 和总显存的 10% 中较大者。
        two, three, per_image = (6, 10, 1792) if rmbg else (4, 8, 1280)
        headroom = max(512 * _MIB, total // 10)
        limit = 1 + int(total >= two * 1024**3) + int(total >= three * 1024**3)
        meta.update(
            vram_free_bytes=free, vram_cached_bytes=cached,
            recommend_batch=max(1, min(limit, (available - headroom) // (per_image * _MIB))),
        )
    except Exception:
        # 部分 PyTorch 构建缺少显存统计接口，仍可正常推理。
        pass
    return meta
