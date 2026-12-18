"""六个图像功能的参数服务，由 catalog.build_feature_registry 统一注册。"""
from .validation import ValidationResult
from .registry import FeatureRegistry

__all__ = [
    "ValidationResult",
    "FeatureRegistry",
]
