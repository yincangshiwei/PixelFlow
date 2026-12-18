"""自动排版比例的目录变更提示。没有可靠通知时，每次复核组内文件。"""
import os

from .paths import io_path, resolved_path

if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    _first = _kernel.FindFirstChangeNotificationW
    _first.argtypes = (wintypes.LPCWSTR, wintypes.BOOL, wintypes.DWORD)
    _first.restype = wintypes.HANDLE
    _next = _kernel.FindNextChangeNotification
    _next.argtypes = (wintypes.HANDLE,)
    _next.restype = wintypes.BOOL
    _close = _kernel.FindCloseChangeNotification
    _close.argtypes = (wintypes.HANDLE,)
    _close.restype = wintypes.BOOL
    _wait = _kernel.WaitForSingleObject
    _wait.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _wait.restype = wintypes.DWORD
    _drive_type = _kernel.GetDriveTypeW
    _drive_type.argtypes = (wintypes.LPCWSTR,)
    _drive_type.restype = wintypes.UINT
    # 文件名、属性、大小、写入时间、创建时间、访问控制。
    _changes = 0x01 | 0x04 | 0x08 | 0x10 | 0x40 | 0x100
    _fixed_disk = 3
    _timeout = 258


def _directory_id(directory):
    if resolved_path(directory) != directory:
        raise ValueError("目录已重定向")
    info = io_path(directory).stat()
    return info.st_dev, info.st_ino


class DirectoryChanges:
    """每份排版索引最多占用 64 个通知句柄，不起线程，也不递归监听子目录。"""
    def __init__(self, directories):
        self._handles = {}
        if os.name != "nt" or len(directories) > 64:
            return
        try:
            for directory in directories:
                if _drive_type(directory.anchor) != _fixed_disk:
                    self.close()
                    return
                identity = _directory_id(directory)
                handle = _first(str(io_path(directory)), False, _changes)
                if handle in (None, wintypes.HANDLE(-1).value):
                    self.close()
                    return
                self._handles[directory] = (handle, identity)
        except (ValueError, OSError):
            self.close()

    def changed(self):
        if not self._handles:
            return True
        dirty = False
        try:
            for directory, (handle, identity) in self._handles.items():
                # 目录本身被移走再同名重建时，旧句柄仍可能有效。
                state = _wait(handle, 0)
                if identity != _directory_id(directory) or state not in (0, _timeout):
                    self.close()
                    return True
                if state == 0:
                    dirty = True
                    if not _next(handle):
                        self.close()
                        return True
        except (ValueError, OSError):
            self.close()
            return True
        return dirty

    def close(self):
        for handle, _ in self._handles.values():
            _close(handle)
        self._handles.clear()
