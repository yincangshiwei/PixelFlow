"""模型子进程使用用户选择的具体文件。主应用无需导入 torch。"""
from contextlib import contextmanager
from pathlib import Path
from threading import get_ident

if __package__:
    from .pixelflow_device import is_oom
else:
    from pixelflow_device import is_oom


def require_checkpoint(filename: str) -> Path:
    path = Path(filename)
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"指定的模型权重不存在或为空，请重新选择 {path}")
    return path


def _matches(model, state) -> bool:
    """只绑定结构和类型完全相同的独立张量。共享参数交给原有加载器。"""
    expected = model.state_dict(keep_vars=True)
    return (expected.keys() == state.keys()
            and len({id(t) for t in expected.values()}) == len(expected)
            and all(value.shape == state[key].shape and value.dtype == state[key].dtype
                    for key, value in expected.items()))


class IncompatibleLayout(Exception):
    """需要从头按模型原有方式加载。"""


@contextmanager
def empty_parameters():
    """仅在隔离进程构造单个模型时延迟参数分配。位置编码和其他缓冲区仍正常构造。"""
    import torch

    register = getattr(torch.nn.modules.module, "register_module_parameter_registration_hook", None)
    if not register:
        raise IncompatibleLayout
    owner = get_ident()

    def empty_parameter(module, name, param):
        if get_ident() == owner:
            if type(param) is not torch.nn.Parameter or param.is_meta:
                raise IncompatibleLayout
            return torch.nn.Parameter(param.detach().to("meta"), requires_grad=param.requires_grad)

    try:
        hook = register(empty_parameter)
        try:
            yield
        finally:
            hook.remove()
    except (TypeError, NotImplementedError, RuntimeError) as exc:
        if is_oom(exc):
            raise
        raise IncompatibleLayout from exc


def assign_weights(model, state, *, loader=None):
    if not _matches(model, state):
        raise IncompatibleLayout
    try:
        result = (loader or model.load_state_dict)(state, strict=True, assign=True)
    except TypeError as exc:
        # 旧版 PyTorch 不支持 assign。
        raise IncompatibleLayout from exc
    if any(t.is_meta for t in model.parameters()) or any(t.is_meta for t in model.buffers()):
        raise IncompatibleLayout
    return result


def try_assign_safetensors(factory, path: Path):
    from safetensors.torch import load_file

    try:
        with empty_parameters():
            model = factory()
        # 在正常设备上下文中读权重，损坏文件及 I/O 错误直接上报。
        assign_weights(model, load_file(str(path), device="cpu"))
    except IncompatibleLayout:
        return None
    return model


def load_checkpoint(model, path: Path):
    """读取单个重命名的权重。结构不匹配时让任务失败，避免加载部分参数。"""
    if path.suffix.lower() == ".safetensors":
        from safetensors.torch import load_model
        load_model(model, str(path), strict=True, device="cpu")
    elif path.suffix.lower() in (".bin", ".pth", ".pt", ".ckpt"):
        import torch
        state = torch.load(str(path), map_location="cpu", weights_only=True)
        if isinstance(state, dict):
            for key in ("model_state_dict", "state_dict"):
                if isinstance(state.get(key), dict):
                    state = state[key]
                    break
        model.load_state_dict(state, strict=True)
    else:
        raise RuntimeError(f"无法识别指定的权重文件 {path.name}")
    return model
