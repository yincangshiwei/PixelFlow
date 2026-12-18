"""从剪贴板的纯文本和文件地址中解析素材路径。"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .refs import _file_uri_to_local_path


@dataclass
class ClipboardPayload:
    """剪贴板内容快照。

    - local_paths: mime urls 解析出的本地文件/文件夹路径
    - has_image:   是否存在位图（截图 / 浏览器复制等）。位图落盘延迟到
                   动作链确认走「save_image」时执行，避免路径导入成功时
                   产生孤儿临时文件
    - html_text:   text/html 或 Windows CF_HTML 原文
    - text:        纯文本内容
    """

    local_paths: list[str] = field(default_factory=list)
    has_image: bool = False
    html_text: str = ""
    text: str = ""


def parse_text_paths(text: str) -> list[str]:
    """从纯文本解析本地路径候选（每行一条，支持 file: URI 与引号包裹）。"""
    candidates: list[str] = []
    if not text:
        return candidates
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        line = line.strip().strip('"').strip("'")
        if not line:
            continue
        if line.lower().startswith("file:"):
            local = _file_uri_to_local_path(line)
            if local:
                candidates.append(local)
            continue
        p = Path(line)
        if p.exists():
            candidates.append(str(p))
    return candidates
