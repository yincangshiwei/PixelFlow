"""在导入运行时模块之前，为独立后端及其维护子进程设置数据根。"""
from pathlib import Path


def configure(data_dir: Path, resource_root: Path | None = None):
    import config
    data = data_dir.resolve()
    config.DATA_DIR = data
    root = resource_root.resolve() if resource_root else data
    config.MODELS_DIR = root / "models" / "matting"
    config.RUNTIME_DIR = root / "runtime"
    # 用户设置与历史版本分开，旧 runtime_settings.json 和 matting_settings.json 不被覆盖。
    config.RUNTIME_SETTINGS_PATH = data / "runtime/runtime_settings.json"
    config.MATTING_SETTINGS_PATH = data / "models/matting/matting_settings.json"
    config.RUNTIME_ENVS_DIR = config.RUNTIME_DIR / "envs"
    config.RUNTIME_UV_DIR = config.RUNTIME_DIR / "uv"
    config.UPSCALE_RUNTIME_DIR = config.RUNTIME_DIR / "upscale"
    config.DLSS5_RUNTIME_DIR = config.UPSCALE_RUNTIME_DIR / "dlss5"
    config.UPSCALE_SETTINGS_PATH = data / "runtime/upscale_settings.json"
