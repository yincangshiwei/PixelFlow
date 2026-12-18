"""公开模型文件。多个来源须指向同一份已锁定大小和 SHA-256 的文件。"""
from __future__ import annotations

import hashlib
from http.client import HTTPException, IncompleteRead
from pathlib import Path
import re
import stat
import time
from typing import Callable
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

_BLOCK = 1024 * 1024


class _Retry(Exception):
    """网络或响应异常。磁盘写入失败和外层取消不在重试范围内。"""


def _network(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except InterruptedError:
        raise
    except HTTPError as exc:
        exc.close()
        raise _Retry(f"HTTP {exc.code}") from None
    except IncompleteRead as exc:
        if exc.partial:
            return exc.partial
        raise _Retry("连接中断") from None
    except (OSError, HTTPException) as exc:
        # 异常文本可能包含代理凭证、临时签名地址或请求头。
        reason = getattr(exc, "reason", exc)
        detail = "连接超时" if isinstance(reason, TimeoutError) else "连接失败"
        code = getattr(reason, "winerror", None) or getattr(reason, "errno", None)
        suffix = f"，错误码 {code}" if isinstance(code, int) else ""
        raise _Retry(f"{detail}（{type(reason).__name__}{suffix}）") from None


def _bounds(response, start, size):
    headers = {key.lower(): value for key, value in response.headers.items()}
    mime = headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if mime in ("text/html", "application/xhtml+xml"):
        raise _Retry("返回了网页，请检查网络或镜像")
    if headers.get("content-encoding", "identity").lower() != "identity":
        raise _Retry("下载响应编码与文件不符")
    if response.status == 206:
        match = re.fullmatch(r"bytes ([0-9]{1,20})-([0-9]{1,20})/([0-9]{1,20})",
                             headers.get("content-range", ""), re.IGNORECASE)
        if not match:
            raise _Retry("下载返回的文件范围无效")
        first, last, total = map(int, match.groups())
        if first != start or not first <= last < size or total != size:
            raise _Retry("下载返回的文件范围不正确")
        end = last + 1
    elif response.status == 200 and not headers.get("content-range"):
        # 不支持续传的源可以从头提供完整文件。绝不能将它追加到已有内容。
        start, end = 0, size
    else:
        raise _Retry(f"下载范围或 HTTP 状态异常（{response.status}）")
    length = headers.get("content-length")
    if length is not None and (not re.fullmatch(r"[0-9]{1,20}", length) or int(length) != end - start):
        raise _Retry("下载响应长度不正确")
    return start, end


def _transfer(part, start, size, label, url, notify, opener):
    headers = {"Accept-Encoding": "identity"}
    if start:
        headers["Range"] = f"bytes={start}-"
    notify(f"连接 {label}", start)
    with _network(opener, Request(url, headers=headers), timeout=45) as response:
        offset, end = _bounds(response, start, size)
        block = _network(response.read, _BLOCK)
        if not block:
            raise _Retry("下载响应为空")
        if block[:256].lstrip(b"\xef\xbb\xbf \t\r\n").lower().startswith((b"<!doctype html", b"<html")):
            raise _Retry("返回了网页，请检查网络或镜像")
        if len(block) > end - offset:
            raise _Retry("下载文件超过预期大小")
        percent = -1
        with part.open("ab" if offset else "wb") as output:
            while block:
                if len(block) > end - offset:
                    raise _Retry("下载文件超过预期大小")
                output.write(block)
                offset += len(block)
                if percent != offset * 100 // size:
                    percent = offset * 100 // size
                    notify(f"下载 · {label}", offset)
                block = _network(response.read, _BLOCK)
        if offset != size:
            raise _Retry("文件未下载完整")


def _size(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return 0
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(f"模型下载文件存在链接或路径无效，请核对 {path}")
    return info.st_size


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(_BLOCK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _part_file(dest: Path, part_dir: Path | None, digest: str) -> Path:
    if part_dir is None:
        return dest.with_name(dest.name + ".part")
    # 维护任务失败时会隔离整个模型目录。分片独立保存，仅复用同一摘要的文件。
    if (part_dir.parent not in dest.parents or part_dir in dest.parents
            or part_dir.resolve() != part_dir.absolute() or part_dir.is_symlink()):
        raise ValueError(f"模型续传目录已重定向或不在模型根目录内，请检查 {part_dir}")
    part_dir.mkdir(exist_ok=True)
    return part_dir / (digest + ".part")


def download_file(dest: Path, candidates: list[tuple[str, str]], size: int, sha256: str,
                  notify: Callable[[str, int], None], *, opener=None, part_dir: Path | None = None) -> None:
    """支持断点、换源和取消。可选独立续传目录，校验后在同一文件系统中原子发布。"""
    if not candidates:
        raise ValueError("没有可用的模型下载源")
    if size <= 0 or not re.fullmatch("[a-fA-F0-9]{64}", sha256):
        raise ValueError("模型下载缺少有效的文件大小或 SHA-256")
    for _, url in candidates:
        parts = urlsplit(url)
        if (parts.scheme != "https" or not parts.hostname or parts.username is not None
                or parts.query or parts.fragment):
            raise ValueError("模型下载源须为不含凭据或查询参数的公开 HTTPS 地址")
    sha256 = sha256.lower()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if _size(dest) == size and _digest(dest) == sha256:
        notify("已校验本地文件", size)
        return
    part = _part_file(dest, part_dir, sha256)
    if _size(part) == size:
        if _digest(part) == sha256:
            notify("已校验本地下载缓存", size)
            part.replace(dest)
            return
        part.unlink()

    errors = []
    attempts = max(4, len(candidates))
    for attempt in range(attempts):
        label, url = candidates[attempt % len(candidates)]
        start = _size(part)
        if attempt == 0 and 0 < start < size:
            notify(f"从已下载的 {start * 100 // size}% 继续下载", start)
        try:
            _transfer(part, start if start < size else 0, size, label, url, notify, opener or urlopen)
        except _Retry as error:
            errors.append(f"{label} · {error}")
            if attempt + 1 < attempts:
                notify(errors[-1] + "，准备重试", min(_size(part), size))
                if (attempt + 1) % len(candidates) == 0:
                    time.sleep(1)
            continue
        notify(f"校验 SHA-256 · {label}", size)
        if _size(part) != size or _digest(part) != sha256:
            part.unlink(missing_ok=True)
            raise ValueError(f"{label} · {dest.name} 的 SHA-256 校验失败，未启用新文件")
        part.replace(dest)
        return
    raise ValueError(f"下载 {dest.name} 失败，请检查网络。" + "。".join(dict.fromkeys(errors)))
