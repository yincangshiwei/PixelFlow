"""模型子进程使用用户选择的具体文件。主应用无需导入 torch。"""
from pathlib import Path


def require_checkpoint(filename: str) -> Path:
    path = Path(filename)
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"指定的模型权重不存在或为空，请重新选择 {path}")
    return path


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
