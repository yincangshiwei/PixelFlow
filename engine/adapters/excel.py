"""按文件版本和列号缓存只读的匹配表。空单元格与无匹配分开处理。"""
from functools import lru_cache
from pathlib import Path
from types import MappingProxyType

from .state import current_version
from .paths import io_path


def lookup(path, match, data, start, *, purpose="metadata"):
    if purpose not in ("metadata","overlay","page","sort"):
        raise ValueError("未知的 Excel 匹配方式")
    if not path or not Path(path).is_absolute() or Path(path).suffix.lower() not in {".xlsx", ".xlsm"}:
        raise ValueError("请选择本机 .xlsx 或 .xlsm 表格")
    version = current_version(path)
    if not version:
        raise ValueError(f"表格不存在 {path}")
    if not (1 <= match <= 16384 and 1 <= data <= 16384 and 1 <= start <= 1048576):
        raise ValueError("Excel 行列号超出范围")
    try:
        return _read(path, version, match, data, start, purpose)
    except Exception as exc:
        raise ValueError(f"读取表格失败 {path}，{exc}") from exc


@lru_cache(maxsize=8)
def _read(path, version, match, data, start, purpose):
    from openpyxl import load_workbook
    table = load_workbook(io_path(path), read_only=True, data_only=True, keep_links=False)
    try:
        mapping = {}
        first = min(match, data)
        for row in table.active.iter_rows(min_row=start, min_col=first,
                                          max_col=max(match, data), values_only=True):
            label = row[match-first]
            if label is None or not str(label).strip():
                continue
            value = row[data-first]
            # 排序保留大小写、文件扩展名及数值类型。匹配时先查主名，再查完整文件名。
            name = str(label).strip()
            if purpose == "sort":
                mapping[name] = value
                continue
            stem = Path(name).stem if "." in name else name
            text = "" if value is None else str(value)
            if purpose == "metadata":
                mapping[stem.casefold()] = text.strip()
            elif purpose == "overlay":
                # 单张图片逐行查找，第一条命中即停止，包括内容为空的行。
                mapping.setdefault(stem.lower(),text)
            else:
                # 排版按每页首图查字典，后面的同名行会替代前面的行。
                mapping[stem.lower()] = text
        return MappingProxyType(mapping)
    finally:
        table.close()
