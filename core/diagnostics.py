"""跨进程的错误说明与日志脱敏。只处理展示文本，不修改实际路径或命令。"""
from __future__ import annotations

import errno
import re


_USERINFO = re.compile(r"(?i)([a-z][a-z0-9+.-]*://)[^/\s?#]+@")
_COOKIE = re.compile(r"""(?i)(\b(?:set-)?cookie["']?\s*:\s*["']?)[^\r\n"']+""")
_SECRET = re.compile(
    r"""(?ix)
    (\b(?:[a-z0-9_-]*?(?:token|password|passwd|api[_-]?key|secret|credential|signature)
    |sig|key|auth|auth_key|access_key_id|awsaccesskeyid|ossaccesskeyid|authorization|proxy-authorization|cookie|set-cookie)
    ["']?\s*[:=]\s*["']?(?:(?:basic|bearer)\s+)?)
    [^\s&"'<>;,}\]]+
    """
)
_BEARER = re.compile(r"(?i)\b(Bearer\s+)[\w.~+/=-]+")
_TOKEN = re.compile(r"\b(?:hf_|gh[pousr]_|github_pat_)[a-zA-Z0-9_]{12,}")
_OMITTED = "\n… 中间部分已省略 …\n"


def safe_text(value, limit=16384) -> str:
    """先隐藏地址、请求头和参数内的凭据，再按需保留错误首尾。"""
    text = value.decode("utf-8", errors="replace") if isinstance(value, bytes) else str(value)
    if "://" in text:
        text = _USERINFO.sub(r"\1***@", text)
    text = _COOKIE.sub(r"\1***", text)
    text = _SECRET.sub(r"\1***", text)
    text = _BEARER.sub(r"\1***", text)
    text = _TOKEN.sub("***", text)
    if limit is None or len(text) <= limit:
        return text
    if limit <= len(_OMITTED) + 1:
        return text[:max(limit, 0)]
    size = limit - len(_OMITTED)
    return text[:size // 2] + _OMITTED + text[-(size - size // 2):]


_ERRORS = (
    ((32, 33), (errno.EBUSY,), r"sharing violation|being used by another process|used by another program|文件.{0,80}?被占用|另一个进程正在使用",
     "文件正在被占用。请关闭打开该文件的程序或其他安装进程，再重试。"),
    ((112, 39), (errno.ENOSPC,), r"no space left on device|not enough space on the disk|disk full|磁盘空间不足|磁盘已满",
     "磁盘空间不足。请清理目标盘和临时目录所在磁盘的空间，再重试。"),
    ((206,), (errno.ENAMETOOLONG,), r"file ?name too long|path too long|filename or extension is too long|路径过长|文件名或扩展名太长",
     "路径过长。请缩短文件名或使用层级较少的目录，再重试。"),
    ((5, 19, 1314), (errno.EACCES, errno.EPERM, errno.EROFS),
     r"permission denied|access (?:is )?denied|read-only file system|operation not permitted|拒绝访问|无写入权限|没有权限",
     "访问被拒绝。请检查当前账号的读写权限和目录保护设置，或改用有权限的目录。"),
    ((2, 3), (errno.ENOENT,), r"no such file or directory|系统找不到指定的(?:文件|路径)",
     "文件或目录不存在。请确认路径正确，文件未被移动或删除。"),
    ((10060, 12002), (errno.ETIMEDOUT,), r"connection timed out|read timed out|read operation timed out|operation timed out|connection timeout|连接超时|下载超时",
     "网络等待超时。请检查网络、代理或镜像是否可用，稍后重试。"),
)


def describe_error(exc, *, path=None, action="") -> str:
    """保留原始异常、路径和错误码，也识别 uv 等工具返回的文本错误。"""
    details = []
    codes, numbers = set(), set()
    paths = []
    current = exc
    for _ in range(5):
        detail = safe_text(current, limit=None).strip()
        if detail and detail not in "\n".join(details):
            details.append(detail)
        stderr = getattr(current, "stderr", None)
        if stderr:
            details.append(safe_text(stderr, limit=None).strip())
        if isinstance(current, OSError):
            if getattr(current, "winerror", None) is not None:
                codes.add(current.winerror)
            elif current.errno is not None:
                numbers.add(current.errno)
            for item in (current.filename, current.filename2):
                if item:
                    paths.append(str(item))
        current = getattr(current, "__cause__", None)
        if current is None:
            break
    raw = "\n".join(details) or type(exc).__name__
    codes.update(map(int, re.findall(r"\bWinError\s+(\d{1,5})\b", raw, re.I)))
    numbers.update(map(int, re.findall(r"\bErrno\s+(\d{1,5})\b", raw, re.I)))
    # Rust 的 os error 代码遵循运行平台，不能把 Linux 的 EACCES 解释为 WinError 13。
    import os
    (codes if os.name == "nt" else numbers).update(map(int, re.findall(r"\bos error\s+(\d{1,5})\b", raw, re.I)))
    # 以系统给出的错误码为准，避免“可能被占用”等上层提示遮住实际原因。
    hint = next((advice for win, posix, _, advice in _ERRORS
                 if codes.intersection(win) or numbers.intersection(posix)), "")
    if not hint:
        hint = next((advice for _, _, pattern, advice in _ERRORS if re.search(pattern, raw, re.I)), "")
    if hint in raw:
        hint = ""
    if not paths and path:
        paths.append(str(path))
    location = " → ".join(dict.fromkeys(item for item in paths if item not in raw))
    return safe_text("\n".join(filter(None, [action, hint, "路径 " + location if location else "", raw])))
