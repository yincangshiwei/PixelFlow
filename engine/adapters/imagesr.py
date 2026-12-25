"""只下载 W4A8、VAE 和三份小配置。固定上游提交和摘要，离线推理。"""
import hashlib
import json
import sys
from urllib.request import urlopen

from core.runtime.model_download import download_file
from core.runtime.sources import imagesr_sources
from engine.adapters.state import atomic_json, current_version

WEIGHT = "Kandinsky-ImageSR-2.0-W4A8-ConvRot.safetensors"
FILES = {
    "model_index.json": (477, "30b0f0c5820935680b243b3b1e388cc57db06f2cfa2d41f091ebcb99b29bbab7"),
    "transformer/config.json": (737, "6ea93df1a9e2279ca858862bbe1b03b1c3fa4568c1c26961022005b0b550bf9f"),
    "vae/config.json": (824, "d37d708148a6d63f00080f2e9ab67904de8a52cb75b2601b1ca9dbd3674850a1"),
    "vae/diffusion_pytorch_model.safetensors": (
        167666902, "f5b59a26851551b67ae1fe58d32e76486e1e812def4696a4bea97f16604d40a3"),
    WEIGHT: (2282267860, "230402d7e2fb34a3b1babc8bb2f6df7cf4a5e001f72f2a9f063cc4fae6d064fd"),
}


class ImageSR:
    def __init__(self, root):
        self.env = root/"runtime/envs/imagesr"
        self.python = self.env/".venv/Scripts/python.exe"
        self.model = root/"models/upscale/imagesr"
        self.env_meta = self.env/"verified.json"
        self.model_meta = self.model/"verified.json"

    def versions(self, weights):
        paths = [self.model/name for name in FILES] if weights else [
            self.python, self.env/".venv/pyvenv.cfg",
            self.env/".venv/Lib/site-packages/kandinsky_image_sr/quantization.py",
            self.env/".venv/Lib/site-packages/torch/version.py",
        ]
        return {str(p):current_version(p) for p in paths}

    def _verified(self, weights):
        """旧版只记录文件版本，写入前已经通过 CUDA BF16 校验。"""
        try:
            path = self.model_meta if weights else self.env_meta
            if not path.is_file() or path.stat().st_size > 65536:
                return {}
            saved = json.loads(path.read_text(encoding="utf-8"))
            versions = self.versions(weights)
            if not isinstance(saved, dict) or not all(versions.values()):
                return {}
            if saved == versions:
                return saved if weights else {"files": saved, "cuda": True, "cpu": True, "torch": ""}
            if (not weights and saved.get("files") == versions
                    and type(saved.get("cpu")) is bool and type(saved.get("cuda")) is bool
                    and (saved["cpu"] or saved["cuda"]) and isinstance(saved.get("torch"), str)):
                return saved
        except (OSError,ValueError):
            pass
        return {}

    def status(self, preference="auto"):
        return self._status(preference, self._verified(False), self._verified(True))

    def _status(self, preference, env, weights):
        cuda, cpu = env.get("cuda", False), env.get("cpu", False)
        exists = self.python.is_file()
        device = ""
        if sys.platform != "win32":
            detail = "ImageSR 当前仅支持 Windows"
        elif not exists:
            detail = "请先安装 ImageSR 依赖"
        elif not env:
            detail = "请校验 ImageSR 环境"
        elif preference == "cuda" and not cuda:
            detail = "ImageSR 的 CUDA 不可用，请切换到自动或 CPU，或修复依赖后复检"
        elif preference == "cpu" and not cpu:
            detail = "ImageSR 的 CPU 运算未通过校验，请修复依赖或改用自动"
        else:
            device = "cuda" if preference != "cpu" and cuda else "cpu"
            label = "CUDA" if device == "cuda" else "CPU（系统内存）"
            detail = f"已就绪 · ImageSR W4A8 · {label}" if weights else "请下载或校验 ImageSR 模型"
        return dict(env_dir=str(self.env), default_dir=str(self.model), exists=exists,
                    ready=bool(device), weights=bool(weights), detail=detail, device=device,
                    cuda=cuda, cpu=cpu, torch=env.get("torch", ""))

    def snapshot(self, preference="auto"):
        env, weights = self._verified(False), self._verified(True)
        info = self._status(preference, env, weights)
        if not info["ready"] or not info["weights"]:
            raise ValueError(info["detail"])
        # 会话身份只取本次通过校验的版本，避免二次读取时混入未经校验的新文件。
        return {"backend":"ImageSR W4A8", "device":preference, "cuda":info["cuda"], "cpu":info["cpu"],
                "files":{**env["files"], **weights}}

    def verify_model(self, progress):
        before = self.versions(True)
        for name, (size, expected) in FILES.items():
            path = self.model/name
            progress("verify", 96, "校验 ImageSR · "+name)
            if not path.is_file() or path.stat().st_size != size:
                raise ValueError("ImageSR 文件缺失或大小不符，请重新下载 · "+name)
            with path.open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                    raise ValueError("ImageSR 文件 SHA-256 校验失败 · "+name)
        if self.versions(True) != before:
            raise ValueError("校验期间 ImageSR 文件发生变化")
        atomic_json(self.model_meta, before)

    def download(self, progress):
        if not self._verified(False):
            raise ValueError("请先安装或校验 ImageSR 环境")
        total = sum(size for size, _ in FILES.values())
        complete = 0
        for name, (size, sha256) in FILES.items():
            def notify(message, count):
                progress("download", (complete+count)*94//total, f"ImageSR · {message} · {name}")
            download_file(self.model/name, imagesr_sources(name), size, sha256, notify,
                          opener=urlopen, part_dir=self.model.parent/".imagesr-parts")
            complete += size
        self.verify_model(progress)

    def maintain(self, action, progress, preference="auto"):
        if sys.platform != "win32":
            raise ValueError("ImageSR 当前仅支持 Windows")
        if action == "download_imagesr":
            return self.download(progress)
        from core.runtime import imagesr_env
        if action == "install_imagesr":
            capabilities = imagesr_env.install(progress, device=preference)
        else:
            self.env_meta.unlink(missing_ok=True)
            # 校验独立于当前偏好，强制设备不可用时仍保存另一个设备的检查结果。
            capabilities = imagesr_env.verify(progress)
        versions = self.versions(False)
        if not all(versions.values()):
            raise ValueError("ImageSR 隔离环境文件不完整")
        atomic_json(self.env_meta, {"files": versions, **capabilities})
        info = self.status(preference)
        if not info["ready"]:
            raise ValueError(info["detail"])
        if action == "verify_imagesr" and self.model.exists():
            self.model_meta.unlink(missing_ok=True)
            self.verify_model(progress)
