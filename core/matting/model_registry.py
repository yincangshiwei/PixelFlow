"""
抠图模型注册表 —— 定义可用模型元信息、硬件建议与隔离环境依赖
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class MattingModelInfo:
    """单个抠图模型的元数据"""
    id: str                          # 内部唯一 ID
    name: str                        # 显示名称
    description: str                 # 简要说明
    source: str                      # 来源平台（modelscope / huggingface）
    repo_id: str                     # 仓库 ID，如 PramaLLC/BEN2
    page_url: str                    # 模型主页
    weight_files: tuple[str, ...]    # 判定「已下载」所需的关键权重文件
    approx_size_mb: int              # 约占用磁盘（MB）
    # 硬件建议
    min_ram_gb: float = 8.0
    recommend_ram_gb: float = 16.0
    min_vram_gb: float = 0.0
    recommend_vram_gb: float = 4.0
    supports_cpu: bool = True
    supports_cuda: bool = True
    notes: str = ""
    # 隔离环境
    python_version: str = "3.12"     # uv venv 目标版本
    # 传给 `uv pip install` 的包规格（顺序有意义时可把 torch 放前）
    env_packages: tuple[str, ...] = ()
    # 校验环境是否就绪时检查的导入/包名
    env_check_packages: tuple[str, ...] = ()
    worker_script: str = ""          # 相对 core/matting/workers/ 的脚本名
    extra: dict = field(default_factory=dict)


# ── 已注册模型 ──
# 说明：依赖装在 runtime/envs/<id>/.venv，不进入主程序/打包体积
MATTING_MODELS: dict[str, MattingModelInfo] = {
    "ben3": MattingModelInfo(
        id="ben3",
        name="BEN3",
        description="Background Erase Network v3，使用 DINOv3，支持逐图自动评分或手动选择候选蒙版。",
        source="modelscope",
        repo_id="PramaLLC/BEN3",
        page_url="https://www.modelscope.cn/models/PramaLLC/BEN3",
        weight_files=("ben3.safetensors",),
        approx_size_mb=464,
        recommend_vram_gb=4.0,
        notes="公开版不含商业融合网络。CUDA 使用半精度，CPU 使用单精度。",
        env_packages=(
            "torch", "torchvision", "numpy", "Pillow", "opencv-python",
            "transformers>=4.56,<5", "huggingface_hub", "safetensors",
            "git+https://github.com/PramaLLC/BEN3.git@4187bdda0c63b1d294a1d695f226b1ef683c4c8f",
        ),
        env_check_packages=(
            "torch", "torchvision", "numpy", "pillow", "cv2",
            "transformers", "huggingface_hub", "safetensors", "ben3",
        ),
        worker_script="ben3_worker.py",
        extra={
            "alt_weight_files": ("ben3.pth",),
            "package": "ben3",
            "class_name": "BEN3",
            "supports_refine": False,
            "infer_size": 1024,
            "modelscope_revision": "1f64c58b9b4d8ef834e2efd4dadf2653f9f9d7f5",
            "huggingface_revision": "65375e59851e9ce58ca5033bfa44f4ff75aa00d5",
            "size_bytes": 464466072,
            "sha256": "07f3d2081eed076edc66ee9fd70531f507f6b9ee6d56e9ebc0627889b6d5dc9e",
        },
    ),
    "ben2": MattingModelInfo(
        id="ben2",
        name="BEN2",
        description=(
            "Background Erase Network v2，高精度前景分割/抠图。"
            "擅长发丝、物体边缘与 4K 场景；在独立 uv 环境中运行。"
        ),
        source="modelscope",
        repo_id="PramaLLC/BEN2",
        page_url="https://www.modelscope.cn/models/PramaLLC/BEN2",
        weight_files=("model.safetensors",),
        approx_size_mb=364,
        min_ram_gb=8.0,
        recommend_ram_gb=16.0,
        min_vram_gb=0.0,
        recommend_vram_gb=4.0,
        supports_cpu=True,
        supports_cuda=True,
        notes=(
            "消费级 GPU 建议 batch≤3；开启边缘精炼会更慢但边缘更细。"
            "无 GPU 时可用 CPU，速度较慢。"
            "依赖通过「配置环境」安装到独立 venv，与主程序隔离。"
        ),
        python_version="3.12",
        env_packages=(
            # torch/torchvision 由 RuntimeManager 按本机 GPU 选择 CUDA 或 CPU 索引安装
            "torch",
            "torchvision",
            "numpy",
            "einops",
            "timm",
            "Pillow",
            "opencv-python-headless",
            "huggingface_hub",
            "safetensors",
            "modelscope",
            # 使用 fork 仓库，避免上游删库导致安装失败
            "git+https://github.com/yincangshiwei/BEN2.git@2c99a5da477b5523585bfa5c893888a6e818a8f6",
        ),
        env_check_packages=(
            "torch",
            "torchvision",
            "numpy",
            "pillow",
            "cv2",  # opencv-python-headless
            "einops",
            "timm",
            "ben2",
            "safetensors",
            "huggingface_hub",
            "modelscope",
        ),
        worker_script="ben2_worker.py",
        extra={
            "alt_weight_files": ("BEN2_Base.pth", "pytorch_model.bin"),
            "package": "ben2",
            "class_name": "BEN_Base",
            "supports_refine": True,
            "infer_size": 1024,
        },
    ),
    "rmbg2": MattingModelInfo(
        id="rmbg2",
        name="RMBG 2.0",
        description=(
            "BRIA AI RMBG v2.0（BiRefNet），通用背景去除。"
            "输出高质量 alpha matte，适合电商/广告/库存图；在独立 uv 环境中运行。"
        ),
        source="modelscope",
        repo_id="briaai/RMBG-2.0",
        page_url="https://www.modelscope.cn/models/briaai/RMBG-2.0",
        weight_files=("model.safetensors",),
        approx_size_mb=900,
        min_ram_gb=8.0,
        recommend_ram_gb=16.0,
        min_vram_gb=0.0,
        recommend_vram_gb=6.0,
        supports_cpu=True,
        supports_cuda=True,
        notes=(
            "固定 1024×1024 推理；消费级 GPU 建议 batch≤2（显存≥8GB 可试 3）。"
            "无 BEN2 式边缘精炼；非商用 CC BY-NC 4.0，商用需向 BRIA 取得许可。"
            "依赖通过「配置环境」安装到独立 venv，与主程序隔离。"
        ),
        python_version="3.12",
        env_packages=(
            # torch/torchvision 由 RuntimeManager 按本机 GPU 选择 CUDA 或 CPU 索引安装
            "torch",
            "torchvision",
            "numpy",
            "Pillow",
            "kornia",
            "transformers",
            "huggingface_hub",
            "safetensors",
            "modelscope",
        ),
        env_check_packages=(
            "torch",
            "torchvision",
            "numpy",
            "pillow",
            "kornia",
            "transformers",
            "safetensors",
            "huggingface_hub",
            "modelscope",
        ),
        worker_script="rmbg2_worker.py",
        extra={
            "alt_weight_files": ("pytorch_model.bin",),
            "package": "transformers",
            "class_name": "AutoModelForImageSegmentation",
            "supports_refine": False,
            "infer_size": 1024,
            # 仓库可能含 ONNX/示例图，下载时忽略以减小体积
            "download_ignore_patterns": (
                "*.onnx",
                "*.onnx_data",
                "onnx/*",
                "*.png",
                "*.jpg",
                "*.jpeg",
                "*.gif",
                "*.webp",
            ),
        },
    ),
}


DEFAULT_MATTING_MODEL = "ben3"


def list_models() -> list[MattingModelInfo]:
    return list(MATTING_MODELS.values())


def get_model_info(model_id: str) -> MattingModelInfo | None:
    return MATTING_MODELS.get(model_id)
