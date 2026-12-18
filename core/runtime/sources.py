"""模型依赖使用的公开镜像。只对本次子进程生效，保留用户指定的私有源。"""
from __future__ import annotations

import os
import re
import subprocess
from urllib.parse import urlsplit

from core.diagnostics import safe_text

PYTHON_MIRROR = "https://mirrors.nju.edu.cn/github-release/astral-sh/python-build-standalone"
TORCH_MIRROR = "https://mirror.sjtu.edu.cn/pytorch-wheels"
PYPI = "https://pypi.org/simple"
TUNA = "https://pypi.tuna.tsinghua.edu.cn/simple"
ALIYUN = "https://mirrors.aliyun.com/pypi/simple"


def imagesr_sources(name: str) -> list[tuple[str, str]]:
    quantized = name.startswith("python/") or name.endswith("ConvRot.safetensors")
    repo = "kandinskylab/Kandinsky-ImageSR-2.0" + ("-W4A8-ConvRot" if quantized else "")
    if quantized:
        ms = "15a3e1ec4508d1b03c591647d48c19305bfeaa66"
        hf = "c2ddce62c716f7b7b5f552eeea96b6dcb15988b7"
    else:
        ms = ("140b6b7d13983fcc82ef5028a352a7232c91049e" if name.startswith("vae/")
              else "933aa00f1eef2716d9300ce2a3a0f838e955300e")
        hf = "124c46dec91d01085e2f13cb791bb8ca04ff5722"
    return [
        ("魔搭 ModelScope", f"https://modelscope.cn/models/{repo}/resolve/{ms}/{name}"),
        ("HF 镜像", f"https://hf-mirror.com/{repo}/resolve/{hf}/{name}"),
        ("Hugging Face", f"https://huggingface.co/{repo}/resolve/{hf}/{name}"),
    ]


def local_failure(detail):
    return bool(re.search(r"permission denied|access (?:is )?denied|拒绝访问|no space|disk full|磁盘空间不足|"
                          r"hash mismatch|hashes do not match|hash check|checksum|failed to write|"
                          r"sharing violation|used by another process|no space left|not enough space|"
                          r"read-only file system|file too long|path too long|(?:winerror|os error) (?:2|3|5|19|32|33|39|112|206)\b",
                          detail, re.I))


def source_failure(detail):
    """只对源连接或源缺包换站。文件操作、校验、版本冲突和设备错误原样报告。"""
    detail = detail.lower()
    if local_failure(detail):
        return False
    return bool(re.search(r"timed? ?out|timeout|tls|ssl|invalid peer certificate|connection|dns error|"
                          r"unable to access|network (?:error|is unreachable)|could not resolve|name resolution|proxy error|"
                          r"failed to clone|git fetch|failed to update https://|repository .*not found|"
                          r"error sending request|failed to (?:fetch|download from)|unexpected eof|"
                          r"not found in the package registry|no matching distribution|there is no version of|"
                          r"there are no versions of|unexpected content.type|invalid content.type|"
                          r"\b(?:401|403|404|407|408|410|429|50[0-9])\b", detail))


def failed_source(result):
    return bool(result.returncode and source_failure(result.stderr or result.stdout or ""))


def report_retry(progress, model, percent, source, result):
    if progress:
        lines = (result.stderr or result.stdout or "").strip().splitlines()
        reason = safe_text(lines[-1], 220) if lines else "源不可用"
        progress(model, percent, f"{source} 不可用，准备切换下载源。{reason}")


def create_venv(run, cmd, *, cwd, timeout, progress, model, percent=20):
    # 明确的本地解释器只在本机执行。用户设置的镜像优先，避免覆盖内网源。
    spec = cmd[cmd.index("--python")+1]
    if (not re.fullmatch(r"3\.\d+(?:\.\d+)?", str(spec))
            or os.environ.get("UV_PYTHON_INSTALL_MIRROR") or os.environ.get("UV_ASTRAL_MIRROR_URL")):
        return run(cmd, timeout=timeout, cwd=cwd)
    if progress:
        progress(model, percent, f"准备 Python {spec}，本机缺少时优先从南京大学镜像下载")
    try:
        result = run(cmd, timeout=timeout, cwd=cwd, env={
            "UV_PYTHON_INSTALL_MIRROR":PYTHON_MIRROR, "UV_HTTP_RETRIES":"1",
            "UV_HTTP_TIMEOUT":os.environ.get("UV_HTTP_TIMEOUT","120")})
    except subprocess.TimeoutExpired:
        result = subprocess.CompletedProcess(cmd, 1, "", "Python 镜像连接超时")
    else:
        if not failed_source(result):
            return result
    report_retry(progress, model, percent, "南京大学 Python 镜像", result)
    if progress:
        progress(model, percent, f"使用 uv 默认源获取同版本 Python {spec}")
    return run(cmd, timeout=timeout, cwd=cwd)


def install_dependencies(run, command, *, cwd, index_args, packages, model, progress,
                         git_env=None, git_fallbacks=()):
    """不并列混用多个索引。只有内置公共源自动兜底，GitHub 故障单独切换。"""
    index = index_args[-1].rstrip("/") if index_args else ""
    git_sources = iter(git_fallbacks)
    sources = [index]
    if index in (TUNA, ALIYUN, "https://pypi.mirrors.ustc.edu.cn/simple", "https://pypi.douban.com/simple"):
        sources += [ALIYUN if index == TUNA else TUNA, PYPI]
    for i, source in enumerate(sources):
        base = [*command, *(["-i", source] if source else [])]
        label = urlsplit(source).hostname if source else "uv 默认源"
        if progress:
            progress(model, 54, f"安装模型依赖 · {label}")
        while True:
            result = run([*base, *packages], timeout=None, cwd=cwd, env={
                **(git_env or {}), "GIT_TERMINAL_PROMPT":"0",
                "UV_HTTP_TIMEOUT":os.environ.get("UV_HTTP_TIMEOUT","120"),
            })
            if not failed_source(result):
                return result
            detail = (result.stderr or result.stdout or "").lower()
            git_failed = any(marker in detail for marker in (
                "git fetch", "git clone", "git operation", "failed to clone", "unable to access 'https://",
                "failed to update https://", "fatal: repository"))
            if git_failed:
                fallback = next(git_sources, None)
                if not fallback:
                    return result
                report_retry(progress, model, 54, "GitHub 加速站", result)
                git_label, packages, git_env = fallback
                if progress:
                    progress(model, 54, f"改用 {git_label} 获取同一版本的模型代码")
                continue
            if i+1 < len(sources):
                report_retry(progress, model, 54, label, result)
            break
    return result
