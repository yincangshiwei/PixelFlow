"""在模型进程内读取当前 CUDA 设备的显存。主程序不加载 torch。"""

import re

_MIB = 1024 ** 2

# 兼容 CUDA、HIP 错误和 PyTorch OutOfMemoryError。路径中的 room、zoom 等不能触发降批。
_OOM = re.compile(r"\boom\b|out\s*of\s*memory|cu(?:blas|dnn)_status_alloc_failed", re.ASCII | re.IGNORECASE)


def error_looks_oom(text: str) -> bool:
    return bool(_OOM.search(text or ""))


def is_oom(exc: BaseException) -> bool:
    return error_looks_oom(f"{type(exc).__name__}: {exc}")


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
