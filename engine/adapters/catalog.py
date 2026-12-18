"""兼容早期调用。功能描述和执行策略在同一入口注册。"""
from services.features.transparent_service import FEATURE_ID
from engine.features.registry import Features


def describe_features():
    return Features().describe()
