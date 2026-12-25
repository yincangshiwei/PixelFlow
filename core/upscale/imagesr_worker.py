"""仅由 ImageSR 的独立 Python 启动。stdin/stdout 每行一条任务或结果。"""
import json
import os
import sys
import traceback
from contextlib import contextmanager, nullcontext
from functools import wraps
from pathlib import Path


def _check_cuda(torch):
    """安装校验和常驻进程启动都用实际运算确认原生 BF16 可用。"""
    if not torch.cuda.is_available():
        raise RuntimeError("ImageSR 未检测到可用的 NVIDIA CUDA 环境")
    if not torch.cuda.is_bf16_supported(including_emulation=False):
        raise RuntimeError("当前 GPU 不支持原生 BF16")
    x = torch.ones((4, 4), device="cuda", dtype=torch.bfloat16)
    if (x @ x).sum().item() != 64:
        raise RuntimeError("CUDA BF16 矩阵计算结果异常")


def _cuda_oom(exc):
    message = str(exc).lower()
    if type(exc).__module__.startswith("torch") and type(exc).__name__ == "OutOfMemoryError":
        return "cpu" not in message and "host memory" not in message
    return isinstance(exc, RuntimeError) and any(marker in message for marker in (
        "cuda out of memory", "cuda error: out of memory", "cuda_error_out_of_memory",
        "cublas_status_alloc_failed", "cudnn_status_alloc_failed",
    ))


def _cuda_failure(exc):
    """只重试明确的 GPU 故障，不将磁盘、权重或参数错误当作显卡问题。"""
    if _cuda_oom(exc) or (type(exc).__module__.startswith("torch")
                          and type(exc).__name__ in ("AcceleratorError", "CudaError")):
        return True
    message = str(exc).lower()
    return isinstance(exc, RuntimeError) and any(marker in message for marker in (
        "cuda out of memory", "cuda error", "cuda driver", "cuda initialization",
        "cublas_status_", "cudnn_status_", "cusparse_status_", "cuda backend",
        "no kernel image is available", "not compiled with cuda", "from the 'cuda' backend",
        "mma-packed w4a8 weight is unsupported on this device",
    ))


def _init_torch(preference):
    if preference not in ("auto", "cpu", "cuda", "offload"):
        raise ValueError("ImageSR 推理设备必须是 auto、cpu 或 cuda")
    threads = max(1, min(12, (os.cpu_count() or 1) - 1))
    if preference == "cpu":
        # 在导入 torch 前隐藏 GPU，避免 CPU 模式初始化 CUDA。
        os.environ.update(CUDA_VISIBLE_DEVICES="-1", OMP_NUM_THREADS=str(threads),
                          MKL_NUM_THREADS=str(threads))
    import torch

    if preference != "cpu":
        try:
            _check_cuda(torch)
            return torch, "cuda"
        except Exception as exc:
            # 试算就耗尽显存时同样先结束本进程，再尝试一次分层加载。
            if preference != "auto" or _cuda_oom(exc):
                raise
    torch.set_num_threads(threads)
    return torch, "cpu"


def _pipeline_loader():
    """ImageSR 只有图像 Transformer 和 VAE，Diffusers 无需初始化文本模型支持。"""
    if "transformers" not in sys.modules and "diffusers" not in sys.modules:
        # 仅在独立进程首次导入时让 Diffusers 走无可选文本库的路径。
        # 退出后恢复正常导入，实际装载和校验仍由原版量化加载器完成。
        sys.modules["transformers"] = None
        try:
            from kandinsky_image_sr.quantization import load_quantized_pipeline
            return load_quantized_pipeline
        except ModuleNotFoundError as exc:
            if (exc.name or "").split(".")[0] != "transformers":
                raise
        finally:
            del sys.modules["transformers"]
    from kandinsky_image_sr.quantization import load_quantized_pipeline
    return load_quantized_pipeline


def _prefer_offload(torch, size, *, loaded=False):
    # 单块峰值实测约 3.16 GiB。拼接归一化时累计图、权重、截断权重和商共 8 个 FP32 通道。
    width, height = size
    extra = (max(width, 1024) * max(height, 1024) - 1024**2) * 32
    required = 3584 * 2**20 + extra
    try:
        free, total = torch.cuda.mem_get_info()
        if total <= 0 or not 0 <= free <= total:
            return False
        if loaded and free < required:
            # 本进程只服务一个模型。预算含已驻留权重，reserved 已包含 allocated 和可复用缓存。
            reserved = torch.cuda.memory_reserved()
            if not 0 <= reserved <= total:
                return False
            free = min(total, free + reserved)
    except (RuntimeError, AttributeError, TypeError, ValueError) as exc:
        return _cuda_oom(exc)
    return free < required


def _cuda_linears(torch, blocks):
    """CPU 加载跳过了 ImageSR 1.1.3 的 CUDA 12 兼容层，按同一规则补上。"""
    from comfy_kitchen import registry
    from comfy_kitchen.tensor import AsymW4A8Int8Layout, QuantizedTensor
    from kandinsky_image_sr.quantization import _ConvRotLinear

    version = torch.version.cuda
    if not version or int(version.split(".")[0]) >= 13 or not registry.is_available("cuda"):
        return
    for name, layer in list(blocks.named_modules()):
        if not isinstance(layer, torch.nn.Linear) or not isinstance(layer.weight, QuantizedTensor):
            continue
        linear = _ConvRotLinear(layer.in_features, layer.out_features, bias=layer.bias is not None, device="meta")
        linear.weight, linear.bias = layer.weight, layer.bias
        triton = layer.weight.layout_cls is AsymW4A8Int8Layout and registry.is_available("triton")
        linear.backend = "triton" if triton else "eager"
        blocks.set_submodule(name, linear.eval())


def _enable_offload(torch, pipeline):
    """权重保留在系统内存。每次只把当前 Transformer 块的参数和缓冲复制到显卡。"""
    class CudaBlock(torch.nn.Module):
        def __init__(self, block):
            super().__init__()
            self.block = block

        def forward(self, *args, **kwargs):
            # functional_call 调用后恢复 CPU 原件，避免把只读权重再拷回主存。
            state = {name: value.to("cuda") for name, value in self.block.named_parameters()}
            state.update((name, value.to("cuda")) for name, value in self.block.named_buffers())
            return torch.func.functional_call(self.block, state, args, kwargs, strict=True)

    transformer = pipeline.transformer
    blocks = transformer.visual_transformer_blocks
    _cuda_linears(torch, blocks)
    for index, block in enumerate(blocks):
        blocks[index] = CudaBlock(block).eval()
    # 编解码、位置编码、时间表、输入与输出层留在 GPU，保持模型原始精度。
    transformer.time_embed_table = transformer.time_embed_table.to("cuda")
    for child in transformer.children():
        if child is not blocks:
            child.to("cuda")
    pipeline.vae.to("cuda")
    if pipeline._execution_device.type != "cuda":
        raise RuntimeError("ImageSR 分块加载未能使用 CUDA backend")


@contextmanager
def _cpu_kernels(torch):
    """仅在独立的 CPU 推理进程中适配 comfy-kitchen 0.2.44 的 eager 算子。"""
    from comfy_kitchen import registry
    from comfy_kitchen.backends.eager import quantization

    functional = torch.nn.functional
    attention = functional.scaled_dot_product_attention
    rotate = quantization._rotate_activation
    multiply = quantization._int8_matmul_accumulate

    # 没有原生 BF16 指令的 CPU 上，注意力和旋转用 FP32 计算后转回模型类型。
    @wraps(attention)
    def cpu_attention(query, key, value, *args, **kwargs):
        with torch.autocast("cpu", enabled=False):
            return attention(query.float(), key.float(), value.float(), *args, **kwargs).to(query.dtype)

    def cpu_rotate(x, h, group_size):
        with torch.autocast("cpu", enabled=False):
            return rotate(x.float(), h.float(), group_size).to(x.dtype)

    # Windows 上的原生 INT8 矩阵乘法很慢。每块点积的绝对值不超过
    # 1024 × 128 × 128 = 2^24，可用 FP32 精确计算，再跨块做 INT32 累加。
    def cpu_multiply(a, b):
        with torch.autocast("cpu", enabled=False):
            result = (a[:, :1024].float() @ b[:1024].float()).int()
            for i in range(1024, a.shape[1], 1024):
                result.add_((a[:, i:i+1024].float() @ b[i:i+1024].float()).int())
            return result

    try:
        functional.scaled_dot_product_attention = cpu_attention
        quantization._rotate_activation = cpu_rotate
        quantization._int8_matmul_accumulate = cpu_multiply
        with registry.use_backend("eager"):
            yield
    finally:
        functional.scaled_dot_product_attention = attention
        quantization._rotate_activation = rotate
        quantization._int8_matmul_accumulate = multiply


def _decode_pairs(torch, qdata, s_rel, codebook):
    """每个权重字节按低位、高位各解出一个 INT8 值，沿用模型的 FP32 乘法和舍入。"""
    bins = torch.arange(256, dtype=torch.int32, device=qdata.device)
    scales = bins.to(torch.uint8).view(torch.float8_e4m3fn).float()
    values = codebook[torch.stack((bins & 15, bins >> 4), dim=1)]
    # 256 种 FP8 尺度 × 256 个压缩字节。INT16 仅用于将两个字节一次取出，不做数值转换。
    table = (values * scales[:, None, None]).round_().clamp_(-127, 127).to(torch.int8)
    pairs = table.view(torch.int16).view(-1)
    offsets = (s_rel.view(torch.uint8).int() << 8).unsqueeze(-1)
    index = offsets + qdata.view(torch.uint8).reshape(*s_rel.shape, -1)
    return pairs.index_select(0, index.reshape(-1)).view(torch.int8).view(qdata.shape[0], -1)


@contextmanager
def _w4a8_kernels(torch):
    """只替换独立进程中已验证的 eager 解码器。不同布局或版本沿用依赖的实现。"""
    from importlib.metadata import PackageNotFoundError, version
    try:
        known = version("comfy-kitchen") == "0.2.44" and hasattr(torch, "float8_e4m3fn")
        if known:
            from comfy_kitchen.backends.eager import w4a8_int8
            original = w4a8_int8._dequant_int4_grouped_to_int8
    except (ImportError, AttributeError, PackageNotFoundError):
        known = False
    if not known:
        yield
        return

    def decode(qdata, s_rel, codebook, group_size):
        nonlocal known
        if (known and group_size == 16 and codebook is not None and codebook.shape == (16,)
                and codebook.dtype == torch.float32 and qdata.dtype == torch.int8
                and qdata.device == s_rel.device == codebook.device
                and s_rel.dtype == torch.float8_e4m3fn and qdata.ndim == s_rel.ndim == 2
                and qdata.shape in ((2560, 1280), (10240, 1280), (2560, 5120))
                and qdata.shape == (s_rel.shape[0], s_rel.shape[1] * 8)
                and qdata.is_contiguous() and s_rel.is_contiguous()):
            try:
                return _decode_pairs(torch, qdata, s_rel, codebook)
            except NotImplementedError:
                # 当前设备缺少所需算子，后续层沿用原实现。显存不足仍由进程统一处理。
                known = False
        return original(qdata, s_rel, codebook, group_size)

    try:
        w4a8_int8._dequant_int4_grouped_to_int8 = decode
        yield
    finally:
        w4a8_int8._dequant_int4_grouped_to_int8 = original


def _render(torch, pipeline, device, task):
    """在单次请求内持有输入和输出，等待下一张图时只保留模型。"""
    from PIL import Image

    kernels = _cpu_kernels(torch) if device == "cpu" else nullcontext()
    with Image.open(task["source"]) as source, torch.inference_mode(), kernels, _w4a8_kernels(torch):
        rgb = source if source.mode == "RGB" else source.convert("RGB")
        image = pipeline(rgb, upscale_factor=task["factor"],
                         creativity=task["creativity"], tile_batch_size=1).images[0]
        image.save(task["output"], format="PNG", compress_level=1)


def run():
    reply = sys.stdout
    sys.stdout = sys.stderr
    pipeline = None
    preference = sys.argv[2] if len(sys.argv) > 2 else "cuda"
    offload = preference == "offload"
    device = None
    for line in sys.stdin:
        try:
            task = json.loads(line)
            size = task.get("size", (1024, 1024))
            if pipeline is None:
                torch, device = _init_torch(preference)
                load_quantized_pipeline = _pipeline_loader()

                weights = Path(sys.argv[1])
                if device == "cuda" and not offload:
                    offload = _prefer_offload(torch, size)
                pipeline = load_quantized_pipeline(str(weights.parent), weights, "cpu" if offload else device)
                if offload:
                    _enable_offload(torch, pipeline)
                elif device == "cpu":
                    # 一次完成 BF16 → FP32 和通道布局转换，省去中间的整份 FP32 卷积权重。
                    pipeline.vae.to(dtype=torch.float32, memory_format=torch.channels_last)
                # Transformer 要求固定 1024 输出块。仅对 VAE 编解码分块，降低峰值。
                pipeline.vae.enable_tiling()
                pipeline.vae.tile_sample_min_size = 512
                pipeline.vae.tile_latent_min_size = 64
            elif device == "cuda" and not offload and _prefer_offload(torch, size, loaded=True):
                # 沿用父进程的显存不足重试通道，先释放整套模型，再按层加载同一张图。
                print(json.dumps({"error": "预计显存不足，需要分层加载", "oom": True}), file=reply, flush=True)
                return
            if device == "cuda":
                torch.cuda.reset_peak_memory_stats()
            _render(torch, pipeline, device, task)
            result = {"backend": "Kandinsky ImageSR 2.0 W4A8", "device": "CPU", "peak_vram_mib": 0}
            if device == "cuda":
                result.update(device=torch.cuda.get_device_name(),
                              peak_vram_mib=round(torch.cuda.max_memory_allocated()/2**20))
                if offload:
                    result["offload"] = True
        except Exception as exc:
            traceback.print_exc(file=sys.stderr)
            result = {"error": f"{type(exc).__name__}: {exc}"[-1600:]}
            if preference in ("auto", "cuda") and device != "cpu" and not offload and _cuda_oom(exc):
                result["oom"] = True
            if preference in ("auto", "offload") and device == "cuda" and _cuda_failure(exc):
                result["fallback_cpu"] = True
            if preference == "offload" and device is None and isinstance(exc, RuntimeError):
                result["fallback_cpu"] = True
        print(json.dumps(result), file=reply, flush=True)
        if "error" in result:
            return


if __name__ == "__main__":
    run()
