"""素材和功能描述使用的数据结构。仅依赖标准库。"""
from .import_entry import ImportEntry, ImportSource, new_entry_id
from .feature_descriptor import FeatureDescriptor, InputKind

__all__ = [
    "ImportEntry",
    "ImportSource",
    "new_entry_id",
    "FeatureDescriptor",
    "InputKind",
]
