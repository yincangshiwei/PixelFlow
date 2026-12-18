"""单图与批量处理器的公共接口。"""
from abc import ABC, abstractmethod
from dataclasses import dataclass
from PIL import Image


@dataclass
class ProcessResult:
    """通用处理结果"""
    input_path: str = ""
    output_path: str = ""
    success: bool = True
    error: str = ""
    details: dict = None

    def __post_init__(self):
        if self.details is None:
            self.details = {}


class BaseProcessor(ABC):
    """
    功能目录通过 FeatureDescriptor 提供处理器工厂。
    具体功能的预览和执行入口见 engine.features.registry。
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """处理器显示名称"""
        ...

    @property
    @abstractmethod
    def description(self) -> str:
        """处理器简要说明"""
        ...

    @property
    def icon(self) -> str:
        """图标字符（可选覆盖）"""
        return "🔧"

    @property
    @abstractmethod
    def preset_id(self) -> str:
        """预设目录名（英文，唯一标识），用作 presets/<preset_id>/ 文件夹名"""
        ...

    @property
    def is_batch_processor(self) -> bool:
        """是否提供接收整批文件的 process_batch 接口。"""
        return False

    def process_batch(self, file_list: list[str], options: dict, output_dir: str, progress_callback=None) -> list[ProcessResult]:
        """
        批量合并处理接口（当 is_batch_processor 为 True 时调用）。
        :param file_list:        输入文件路径列表
        :param options:          用户参数
        :param output_dir:       输出目录
        :param progress_callback: 可选的回调函数 progress_callback(current, total, msg)
        :return:                 处理结果列表
        """
        raise NotImplementedError("Batch processor must implement process_batch()")

    @abstractmethod
    def process(self, img: Image.Image, options: dict) -> tuple[Image.Image, dict]:
        """处理单张图片"""
        ...

    @abstractmethod
    def default_options(self) -> dict:
        """返回该处理器的出厂默认参数"""
        ...
