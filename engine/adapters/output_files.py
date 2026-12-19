"""输出规划使用的只读本机文件系统查询。"""
from __future__ import annotations

import os
import stat
import sys
import unicodedata
from pathlib import Path

from core.image_io import coerce_writable_format, is_raw_ext, is_raw_path
from core.diagnostics import describe_error
from engine.domain.output import FileStamp, NonFilePath
from .paths import io_path, plain_path, resolved_path


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _open_path = _kernel.CreateFileW
    _open_path.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                           wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    _open_path.restype = wintypes.HANDLE
    _kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    _kernel.CloseHandle.restype = wintypes.BOOL

    def _check_access(path: Path, access: int, flags=0):
        share_all, open_existing = 7, 3
        handle = _open_path(str(io_path(path)), access, share_all, None, open_existing, flags, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        _kernel.CloseHandle(handle)


def _can_create(directory: Path, *, subfolder: bool) -> bool:
    """只查询当前用户的创建权限。生成清单时不在用户目录写探测文件。"""
    if os.name != "nt":
        return os.access(directory, os.W_OK | os.X_OK)

    # Windows 的 os.access(W_OK) 不检查目录 ACL。请求打开已有目录，
    # 已有目标目录需要 FILE_ADD_FILE，缺少下层目录时需要 FILE_ADD_SUBDIRECTORY。
    access = 0x0004 if subfolder else 0x0002
    _check_access(directory, access, flags=0x02000000)  # FILE_FLAG_BACKUP_SEMANTICS
    return True


def path_key(path: Path) -> str:
    """平台默认比较规则。特殊卷可在规划时注入该卷的键函数。"""
    if sys.platform == "darwin":
        return unicodedata.normalize("NFD", str(path)).casefold()
    return os.path.normcase(str(plain_path(path)))


def _validate_path(path: Path) -> None:
    if not path.is_absolute() or ".." in path.parts or "\0" in str(path):
        raise ValueError(f"必须提供不含父级跳转的绝对路径 {path}")
    if os.name == "nt":
        reserved = (os.path.isreserved(path) if hasattr(os.path, "isreserved")
                    else path.is_reserved() or any(
                        ":" in part or part.endswith((" ", ".")) for part in path.parts[1:]
                    ))
        if reserved:
            raise ValueError(f"路径含系统保留名称 {path}")


def absolute_path(value: str) -> Path:
    path = Path(value)
    _validate_path(path)
    return resolved_path(path)


def file_stamp(path: Path | str) -> FileStamp | None:
    """待写路径必须是普通文件或尚不存在，拒绝跟随目标链接。"""
    path = Path(path)
    _validate_path(path)
    try:
        info = io_path(path).lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise NonFilePath(f"路径不是普通文件 {path}")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def is_readonly(path: Path) -> bool:
    info = io_path(path).lstat()
    if os.name == "nt":
        return bool(info.st_file_attributes & stat.FILE_ATTRIBUTE_READONLY)
    return not (info.st_mode & 0o222) or not os.access(path, os.W_OK)


def require_writable_file(path: Path, *, replace=True) -> None:
    if is_readonly(path):
        raise PermissionError(f"文件只读，可复制或另存到有写入权限的目录 {path}")
    if os.name == "nt":
        # 改名和移除需要 DELETE。替换内容还要检查 FILE_WRITE_DATA，不能只看只读属性。
        # 共享打开可识别其他程序拒绝删除或写入的占用，不截断、不更改文件。
        try:
            _check_access(path, 0x10000 | (0x0002 if replace else 0))
        except OSError as exc:
            raise PermissionError(describe_error(exc, path=path)) from exc


def check_folder(folder: Path, root: Path) -> None:
    """所选根目录已解析。拒绝其子树中指向其他位置的链接及文件。"""
    _validate_path(folder)
    resolved = resolved_path(folder)
    if resolved != folder or not resolved.is_relative_to(root):
        raise ValueError(f"输出目录有重定向或超出所选目录 {folder}")
    for current in (folder, *folder.parents):
        try:
            info = io_path(current).lstat()
        except FileNotFoundError:
            continue
        if not stat.S_ISDIR(info.st_mode):
            raise ValueError(f"输出目录不可用 {current}")
        try:
            writable = _can_create(current, subfolder=current != folder)
        except OSError as exc:
            label = "目录无写入权限" if isinstance(exc, PermissionError) else "无法检查目录写入权限"
            raise ValueError(describe_error(exc, path=current, action=label)) from exc
        if not writable:
            raise ValueError(describe_error(f"目录无写入权限 {current}"))
        return
    raise ValueError(f"找不到可用的输出目录 {folder}")


def image_format(requested: str, source: Path) -> tuple[str, bool]:
    """复用旧解码器的相机格式清单，扩展名只取可写格式。"""
    # 显式格式独立校验，避免 RAW 的默认 PNG 回退掩盖非法格式。
    fmt = coerce_writable_format(requested, None if requested else source)
    if fmt not in ("png", "jpg", "webp", "bmp", "tiff", "gif"):
        raise ValueError(f"不支持的输出格式 {requested}")
    return fmt, is_raw_path(source) or is_raw_ext(requested)
