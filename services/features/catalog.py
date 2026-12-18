"""构建引擎使用的功能目录和参数服务。

顺序与历史菜单一致（高清放大插在基础处理之后）：
  transparent_image → basic_process → upscale → img2doc → image_overlay → metadata_edit

"""
from __future__ import annotations

from typing import Any, Optional

from .basic_service import BasicService, FEATURE_ID as BASIC_ID
from .metadata_service import MetadataService, FEATURE_ID as METADATA_ID
from .overlay_service import OverlayService, FEATURE_ID as OVERLAY_ID
from .img2doc_service import Img2DocService, FEATURE_ID as IMG2DOC_ID
from .transparent_service import TransparentService, FEATURE_ID as TRANSPARENT_ID
from .upscale_service import UpscaleService, FEATURE_ID as UPSCALE_ID
from .registry import FeatureRegistry

# 完整菜单顺序 —— 测试与菜单基线
EXPECTED_FEATURE_ORDER = [
    TRANSPARENT_ID,
    BASIC_ID,
    UPSCALE_ID,
    IMG2DOC_ID,
    OVERLAY_ID,
    METADATA_ID,
]

# feature_id → Service 类（按菜单顺序构建）
_SERVICE_TYPES: list[tuple[str, type]] = [
    (TRANSPARENT_ID, TransparentService),
    (BASIC_ID, BasicService),
    (UPSCALE_ID, UpscaleService),
    (IMG2DOC_ID, Img2DocService),
    (OVERLAY_ID, OverlayService),
    (METADATA_ID, MetadataService),
]


def build_feature_registry() -> tuple[FeatureRegistry, dict[str, Any]]:
    """按功能顺序构建注册表和对应的参数服务。"""
    registry = FeatureRegistry()
    services: dict[str, Any] = {}

    for fid, svc_cls in _SERVICE_TYPES:
        svc = svc_cls()
        registry.register(svc.descriptor)
        services[fid] = svc

    return registry, services


_default_registry: Optional[FeatureRegistry] = None
_default_services: Optional[dict[str, Any]] = None


def get_default_catalog(
    *,
    force_reload: bool = False,
) -> tuple[FeatureRegistry, dict[str, Any]]:
    """进程内单例目录（菜单 / 预设权威入口）。"""
    global _default_registry, _default_services
    if force_reload or _default_registry is None or _default_services is None:
        _default_registry, _default_services = build_feature_registry()
    return _default_registry, _default_services


def reset_default_catalog() -> None:
    """测试用：清空单例。"""
    global _default_registry, _default_services
    _default_registry = None
    _default_services = None
