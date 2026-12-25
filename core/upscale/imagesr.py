"""Kandinsky ImageSR 常驻子进程。连续预览和批处理共用，空闲后释放模型。"""
import json
import os
import subprocess
import threading
import time
from collections import deque
from pathlib import Path
from queue import Empty, Queue
from tempfile import TemporaryDirectory

from PIL import Image

from core.diagnostics import model_failure, stderr_lines
from .imagesr_plan import check_output

_lock = threading.RLock()
_process = _identity = _idle = None
_stderr_tail = _stderr_thread = None


def _drain_stderr(stream, tail):
    try:
        tail.extend(stderr_lines(stream))
    finally:
        stream.close()


def shutdown(*, error=None, stage="infer"):
    global _process, _identity, _idle, _stderr_tail, _stderr_thread
    with _lock:
        if _idle:
            _idle.cancel()
            _idle = None
        if _process:
            code = _process.poll()
            if code is None:
                _process.kill()
            _process.wait()
            _process.stdin.close()
            _process.stdout.close()
            if _stderr_thread is not None and _stderr_thread.is_alive():
                _stderr_thread.join(timeout=.25)
            if error is not None or code:
                model_failure("ImageSR", stage, error or "进程意外退出", device=_identity[1],
                              exit_code=code, stderr="\n".join(list(_stderr_tail)))
            _process = _identity = _stderr_thread = _stderr_tail = None


def _expire():
    with _lock:
        if _idle is threading.current_thread():
            shutdown()


def _request(child, task, cancelled, timeout):
    messages = Queue()

    def receive():
        try:
            messages.put(child.stdout.readline(16384))
        except (ValueError, OSError):
            messages.put("")

    child.stdin.write(json.dumps(task)+"\n")
    child.stdin.flush()
    threading.Thread(target=receive, daemon=True).start()
    deadline = time.monotonic() + timeout
    while True:
        if cancelled():
            raise InterruptedError("已取消 ImageSR 放大")
        if time.monotonic() >= deadline:
            raise TimeoutError(f"ImageSR 单图处理超过 {timeout//60} 分钟，请降低倍率或输入尺寸")
        try:
            line = messages.get(timeout=.25)
            break
        except Empty:
            continue
    if not line:
        # Windows 关闭 stdout 早于进程句柄就绪。短暂等待，保留真实崩溃码。
        try:
            child.wait(timeout=.25)
        except subprocess.TimeoutExpired:
            pass
        raise RuntimeError("ImageSR 进程意外退出，请复检环境、可用内存和显存")
    return json.loads(line)


def _timeout(size, device):
    # CPU 按 1024 像素输出块逐一计算，相邻块重叠 25%，预留每块的处理时间。
    if device in ("cuda", "offload"):
        return 1800
    cols, rows = (1 + (max(0, n - 1024) + 767)//768 for n in size)
    return 1800 * cols * rows


def _infer(python, weights, identity, task, cancelled):
    global _process, _identity, _idle, _stderr_tail, _stderr_thread
    preference = identity["device"]
    if preference not in ("auto", "cpu", "cuda"):
        raise ValueError("ImageSR 推理设备无效")
    device = "cuda" if preference == "auto" and not identity["cpu"] else preference
    with _lock:
        # 上一张已触发分层加载时，连续任务沿用同一个 GPU 进程。
        if _identity == (identity, "offload") and _process and _process.poll() is None:
            device = "offload"
        if _idle:
            _idle.cancel()
            _idle = None
        try:
            while True:
                if cancelled():
                    raise InterruptedError("已取消 ImageSR 放大")
                if _identity != (identity, device) or not _process or _process.poll() is not None:
                    shutdown()
                    worker = Path(__file__).with_name("imagesr_worker.py")
                    _process = subprocess.Popen(
                        [str(python), "-I", "-B", "-X", "utf8", str(worker), str(weights), device],
                        cwd=Path(python).parent,
                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                        encoding="utf-8", errors="replace",
                        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),
                        env={**os.environ, "HF_HUB_OFFLINE":"1", "HF_HUB_DISABLE_PROGRESS_BARS":"1",
                             "TRANSFORMERS_OFFLINE":"1", "HF_HUB_DISABLE_TELEMETRY":"1"})
                    _identity = (identity, device)
                    _stderr_tail = deque(maxlen=80)
                    _stderr_thread = threading.Thread(target=_drain_stderr, args=(_process.stderr, _stderr_tail),
                                                      name="imagesr-stderr", daemon=True)
                    _stderr_thread.start()
                data = _request(_process, task, cancelled, _timeout(task["size"], device))
                if "error" not in data:
                    break
                if device in ("auto", "cuda") and data.get("oom") is True:
                    # 整个 CUDA 进程退出后再试分层加载，避免保留失败任务占用的显存。
                    shutdown(error=data["error"], stage="fallback-offload")
                    device = "offload"
                    continue
                if (preference == "auto" and identity["cpu"] and device != "cpu"
                        and data.get("fallback_cpu") is True):
                    shutdown(error=data["error"], stage="fallback-cpu")
                    device = "cpu"
                    continue
                raise RuntimeError("ImageSR 推理失败 · "+data["error"])
            if data.get("offload"):
                data["warning"] = "ImageSR 已使用系统内存分层加载权重，由 GPU 计算"
            elif preference == "auto" and data.get("device") == "CPU" and (device == "cpu" or identity["cuda"]):
                data["warning"] = "ImageSR 的 CUDA 不可用或显存不足，已使用 CPU 和系统内存完成处理"
        except InterruptedError:
            shutdown()
            raise
        except Exception as exc:
            if _process is None:
                model_failure("ImageSR", "start", exc, device=device)
            shutdown(error=exc)
            raise
        _idle = threading.Timer(90, _expire)
        _idle.daemon = True
        _idle.start()
        return data


def _rgb_view(image):
    """复用已解码的 RGB 内存，独立保存图像信息和编码参数。"""
    image.load()
    try:
        # 同 Pillow 的 copy()，但输入只读、输出由调用方独占，均不需要 im.copy()。
        return image._new(image.im)
    except (AttributeError, TypeError):
        return image.copy()


def _write_source(image, source):
    alpha = None
    if image.has_transparency_data:
        # 调色板和颜色键透明仍需由 Pillow 解码，常见的 RGBA/LA 直接取一层。
        alpha = (image if image.mode in ("RGBA", "LA") else image.convert("RGBA")).getchannel("A")
    rgb = _rgb_view(image) if image.mode == "RGB" else image.convert("RGB")
    rgb.save(source, compress_level=1)
    return alpha


def _read_result(output, size):
    with Image.open(output) as generated:
        if generated.size != size or generated.mode != "RGB":
            raise ValueError("ImageSR 返回的尺寸或颜色模式不符")
        if generated.format != "PNG" or generated.is_animated:
            return generated.copy()
        # 单帧 PNG 完整解码后不再依赖临时文件，也不保留文件名或 PNG 解码器。
        return _rgb_view(generated)


def upscale(image, options, python, weights, identity, cancelled=lambda: False, *,
            output_format="png", available_memory=None):
    factor, creativity = int(options["factor"]), options["creativity"]
    if factor not in (1,2,4) or type(creativity) is not int or not 0 <= creativity <= 8:
        raise ValueError("ImageSR 倍率或创造力无效")
    size = tuple(n*factor for n in image.size)
    check_output(image.size, size, output_format, available_memory)
    if cancelled():
        raise InterruptedError("已取消 ImageSR 放大")
    with TemporaryDirectory(prefix="pf-imagesr-") as folder:
        source, output = Path(folder)/"in.png", Path(folder)/"out.png"
        alpha = _write_source(image, source)
        if cancelled():
            raise InterruptedError("已取消 ImageSR 放大")
        task = dict(source=str(source),output=str(output),factor=factor,creativity=creativity,size=size)
        details = _infer(python, weights, identity, task, cancelled)
        if cancelled():
            raise InterruptedError("已取消 ImageSR 放大")
        result = _read_result(output, size)
        if alpha is not None:
            result.putalpha(alpha if factor==1 else alpha.resize(size,Image.Resampling.LANCZOS))
        return result, {**details, "factor":factor, "creativity":creativity,
                        "original_size":image.size,"output_size":size, "alpha":alpha is not None}
