"""
运行时环境管理器

设计要点：
- 主程序（含打包 exe）保持轻量，不内嵌 torch / ben2
- 每个抠图模型使用独立的 uv 虚拟环境，避免依赖版本冲突
- 推理时通过子进程调用对应环境的 python + worker 脚本
- 可自动检测系统 Python；可自动下载安装 uv（到 runtime/uv/）
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from http.client import HTTPException
from pathlib import Path
from typing import Callable

import config
from core.diagnostics import describe_error, safe_text
from core.runtime import sources


ProgressCb = Callable[[str, float, str], None]  # stage, percent, message

# 默认 PyPI 镜像（仅用于本应用 `uv pip install -i …`，不改用户全局 pip/uv 配置）
DEFAULT_PIP_INDEX_URL = sources.TUNA

# 常用镜像快捷项（UI 下拉用）
PIP_INDEX_PRESETS: tuple[tuple[str, str], ...] = (
    ("清华大学", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("阿里云", "https://mirrors.aliyun.com/pypi/simple"),
    ("中科大", "https://pypi.mirrors.ustc.edu.cn/simple"),
    ("豆瓣", "https://pypi.douban.com/simple"),
    ("官方 PyPI", "https://pypi.org/simple"),
)

# GitHub 访问代理（前缀模式：proxy + 原始 https URL）
# 用于 git+https://github.com/... 依赖与从 GitHub 下载资源；不改用户全局 git 配置
DEFAULT_GITHUB_PROXY = "https://ghproxy.net/"

GITHUB_PROXY_PRESETS: tuple[tuple[str, str], ...] = (
    ("ghproxy.net", DEFAULT_GITHUB_PROXY),
    ("ghfast", "https://ghfast.top/"),
    ("gitclone", "https://gitclone.com/"),
    ("不使用代理（直连 GitHub）", ""),
)

# Git for Windows 官方下载页
GIT_DOWNLOAD_URL = "https://git-scm.com/downloads/win"

# PyTorch 官方 wheel / GPU 系列清单（见 gpu_catalog）
from core.runtime.gpu_catalog import (  # noqa: E402
    PYTORCH_WHL_BASE,
    GpuMatchResult,
    match_gpu,
)

# 需要走 PyTorch 专用索引的包名（小写）
_TORCH_INDEX_PACKAGES = frozenset({"torch", "torchvision", "torchaudio"})
# 驱动下载页（提示用户升级）
NVIDIA_DRIVER_URL = "https://www.nvidia.com/Download/index.aspx"

# Microsoft VC++ 2015–2022 可再发行组件（x64）官方说明页
VC_REDIST_HELP_URL = (
    "https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist"
)
# 直接下载（x64）；安装后建议重启
VC_REDIST_X64_URL = "https://aka.ms/vs/17/release/vc_redist.x64.exe"

# System32 中 msvcp140/vcruntime140 的最低建议版本（VS 2022 运行库量级）
# 低于此版本时，PyTorch 等原生扩展常见 WinError 1114 / c10.dll 加载失败
_VC_MIN_OK: tuple[int, int, int] = (14, 40, 0)
# 能凑合但偏旧
_VC_MIN_WARN: tuple[int, int, int] = (14, 30, 0)


# ── 数据结构 ──

@dataclass
class PythonInfo:
    path: str = ""
    version: str = ""
    major: int = 0
    minor: int = 0
    executable_ok: bool = False
    is_64bit: bool = True
    note: str = ""

    @property
    def version_tuple(self) -> tuple[int, int]:
        return self.major, self.minor

    @property
    def display(self) -> str:
        if not self.path:
            return "未检测到"
        bit = "64-bit" if self.is_64bit else "32-bit"
        return f"{self.version} ({bit})  ·  {self.path}"


@dataclass
class UvInfo:
    path: str = ""
    version: str = ""
    found: bool = False
    source: str = ""  # path / bundled / not_found

    @property
    def display(self) -> str:
        if not self.found:
            return "未安装"
        return f"{self.version or 'ok'}  ·  {self.path}  [{self.source}]"


@dataclass
class GitInfo:
    """本机 Git 客户端检测结果（安装 git+https 依赖必需）。"""
    path: str = ""
    version: str = ""
    found: bool = False

    @property
    def display(self) -> str:
        if not self.found:
            return "未安装"
        ver = self.version or "ok"
        return f"{ver}  ·  {self.path}" if self.path else ver


@dataclass
class ModelEnvStatus:
    model_id: str
    env_dir: str
    python_path: str = ""
    ready: bool = False
    python_version: str = ""
    missing_packages: list[str] = field(default_factory=list)
    detail: str = ""
    # 失败原因分类："" / missing / dll / probe / other
    fail_kind: str = ""
    # 隔离环境内 torch 构建信息（校验后填充）
    torch_version: str = ""
    torch_cuda_available: bool = False
    torch_cuda_version: str = ""
    torch_build: str = ""  # cuda / cpu / unknown / ""
    torch_error: str = ""


@dataclass
class NvidiaGpuEntry:
    """单张 NVIDIA GPU 的探测结果（多卡机器逐张记录）。"""
    index: int = 0
    name: str = ""
    driver_version: str = ""
    compute_cap: str = ""
    compute_major: int = 0
    compute_minor: int = 0
    memory_mb: int = 0

    @property
    def sm_tag(self) -> str:
        if self.compute_major <= 0:
            return ""
        return f"sm_{self.compute_major}{self.compute_minor}"

    @property
    def memory_gb(self) -> float:
        return round(self.memory_mb / 1024.0, 2) if self.memory_mb > 0 else 0.0


@dataclass
class NvidiaGpuInfo:
    """本机 NVIDIA 驱动/GPU 探测（不依赖 torch，供安装策略使用）。"""
    available: bool = False
    gpu_names: list[str] = field(default_factory=list)
    driver_version: str = ""
    # nvidia-smi 报告的「最高支持 CUDA」版本，如 "12.6"
    cuda_version: str = ""
    cuda_major: int = 0
    cuda_minor: int = 0
    # 计算能力，如 12.0 → Blackwell sm_120
    # 注意：多卡机器上这是「能力最高的一张」，不是 nvidia-smi 的第一行
    compute_cap: str = ""
    compute_major: int = 0
    compute_minor: int = 0
    detail: str = ""
    # 逐卡明细（多卡机器：核显+独显 / 新旧卡混插时用于正确判定能力）
    gpus: list[NvidiaGpuEntry] = field(default_factory=list)

    @property
    def primary_name(self) -> str:
        return self.gpu_names[0] if self.gpu_names else ""

    @property
    def best_gpu(self) -> NvidiaGpuEntry | None:
        """计算能力最高的一张卡（与 compute_cap 字段一致）。"""
        best: NvidiaGpuEntry | None = None
        for g in self.gpus:
            if best is None or (g.compute_major, g.compute_minor) > (
                best.compute_major, best.compute_minor
            ):
                best = g
        return best

    @property
    def max_memory_mb(self) -> int:
        return max((g.memory_mb for g in self.gpus), default=0)

    @property
    def sm_tag(self) -> str:
        """如 sm_120、sm_89；未知则空。"""
        if self.compute_major <= 0:
            return ""
        return f"sm_{self.compute_major}{self.compute_minor}"

    @property
    def display(self) -> str:
        if not self.available:
            return self.detail or "未检测到 NVIDIA GPU"
        name = self.primary_name or "NVIDIA GPU"
        bits = [name]
        if self.driver_version:
            bits.append(f"驱动 {self.driver_version}")
        if self.cuda_version:
            bits.append(f"CUDA≤{self.cuda_version}")
        if self.sm_tag:
            bits.append(self.sm_tag)
        return " · ".join(bits)


@dataclass
class TorchInstallPlan:
    """创建/修复环境时的 torch 安装方案。"""
    flavor: str = "cpu"           # cuda / cpu
    cuda_tag: str = ""            # cu124 / cu126 / …
    index_url: str = ""           # 空=走普通 PyPI 镜像
    reason: str = ""
    nvidia: NvidiaGpuInfo | None = None
    # 主流系列匹配
    match: GpuMatchResult | None = None
    candidate_tags: list[str] = field(default_factory=list)
    driver_ok: bool = True
    driver_hint: str = ""

    @property
    def display(self) -> str:
        if not self.driver_ok:
            return self.driver_hint
        if self.flavor == "cuda":
            return f"CUDA 版 ({self.cuda_tag})"
        return "CPU 版"


# nvidia-smi 探测缓存
_nvidia_cache: NvidiaGpuInfo | None = None
_nvidia_cache_lock = threading.Lock()


def detect_nvidia_gpu(*, force: bool = False) -> NvidiaGpuInfo:
    """
    通过 nvidia-smi 检测本机 NVIDIA GPU（不依赖 torch）。
    用于决定创建模型环境时安装 CUDA 版还是 CPU 版 PyTorch。
    """
    global _nvidia_cache
    with _nvidia_cache_lock:
        if not force and _nvidia_cache is not None:
            return _nvidia_cache

    info = NvidiaGpuInfo()
    smi = shutil.which("nvidia-smi")
    if not smi:
        info.detail = "未找到 nvidia-smi（无 NVIDIA 驱动或不在 PATH）"
        with _nvidia_cache_lock:
            _nvidia_cache = info
        return info

    # 查询 GPU 名称 + 驱动 + 计算能力 + 显存
    # 逐级降级：老驱动的 nvidia-smi 可能不支持 compute_cap / memory.total，
    # 此时仍要拿到 GPU 名称，让上层可用名称正则兜底判定架构（高清放大门禁依赖此路径）
    field_sets = (
        "name,driver_version,compute_cap,memory.total",
        "name,driver_version,compute_cap",
        "name,driver_version",
    )
    r = None
    last_err = ""
    for fields in field_sets:
        try:
            cand = _run(
                [smi, f"--query-gpu={fields}", "--format=csv,noheader,nounits"],
                timeout=15,
            )
        except Exception as e:
            info.detail = f"nvidia-smi 执行失败: {e}"
            with _nvidia_cache_lock:
                _nvidia_cache = info
            return info
        if cand.returncode == 0:
            r = cand
            break
        last_err = _strip_ansi((cand.stderr or cand.stdout or "")[:300])

    if r is None:
        info.detail = f"nvidia-smi 返回错误: {last_err or '未知'}"
        with _nvidia_cache_lock:
            _nvidia_cache = info
        return info

    names: list[str] = []
    entries: list[NvidiaGpuEntry] = []
    driver = ""
    for idx, line in enumerate((r.stdout or "").splitlines()):
        line = line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        if not parts or not parts[0]:
            continue
        entry = NvidiaGpuEntry(index=idx, name=parts[0])
        if len(parts) > 1 and parts[1]:
            entry.driver_version = parts[1]
            if not driver:
                driver = parts[1]
        if len(parts) > 2 and parts[2]:
            entry.compute_cap = parts[2]
            m_cc = re.match(r"(\d+)\.(\d+)", parts[2])
            if m_cc:
                entry.compute_major = int(m_cc.group(1))
                entry.compute_minor = int(m_cc.group(2))
        if len(parts) > 3 and parts[3]:
            try:
                entry.memory_mb = int(float(parts[3]))
            except (TypeError, ValueError):
                entry.memory_mb = 0
        names.append(entry.name)
        entries.append(entry)

    if not names:
        info.detail = "nvidia-smi 未列出 GPU"
        with _nvidia_cache_lock:
            _nvidia_cache = info
        return info

    info.available = True
    info.gpu_names = names
    info.gpus = entries
    info.driver_version = driver

    # 多卡机器（核显+独显 / 新旧卡混插）：以「计算能力最高的一张」为准，
    # 否则第一张是旧卡时会把整机误判为旧架构（影响 CUDA 标签选择与高清放大门禁）
    best: NvidiaGpuEntry | None = None
    for g in entries:
        if best is None or (g.compute_major, g.compute_minor) > (
            best.compute_major, best.compute_minor
        ):
            best = g
    if best is not None and best.compute_cap:
        info.compute_cap = best.compute_cap
        info.compute_major = best.compute_major
        info.compute_minor = best.compute_minor

    # 头部 CUDA Version（驱动支持的最高 CUDA）
    try:
        r2 = _run([smi], timeout=15)
        text = (r2.stdout or "") + "\n" + (r2.stderr or "")
        m = re.search(r"CUDA\s+(?:UMD\s+)?Version\s*:\s*(\d+)\.(\d+)", text, re.I)
        if m:
            info.cuda_major = int(m.group(1))
            info.cuda_minor = int(m.group(2))
            info.cuda_version = f"{info.cuda_major}.{info.cuda_minor}"
    except Exception:
        pass

    info.detail = info.display
    with _nvidia_cache_lock:
        _nvidia_cache = info
    return info


def match_local_gpu(*, force_detect: bool = False) -> GpuMatchResult:
    """检测本机 GPU 并套用主流系列匹配清单。"""
    nv = detect_nvidia_gpu(force=force_detect)
    return match_gpu(
        has_gpu=bool(nv.available),
        gpu_name=nv.primary_name,
        compute_cap=nv.compute_cap,
        compute_major=nv.compute_major,
        compute_minor=nv.compute_minor,
        driver_version=nv.driver_version,
        driver_cuda=nv.cuda_version,
        driver_cuda_major=nv.cuda_major,
        driver_cuda_minor=nv.cuda_minor,
    )


def resolve_torch_cuda_tag(
    cuda_major: int,
    cuda_minor: int,
    *,
    compute_major: int = 0,
    compute_minor: int = 0,
    gpu_name: str = "",
) -> str:
    """按主流系列清单选择最优 CUDA 标签。"""
    m = match_gpu(
        has_gpu=True,
        gpu_name=gpu_name,
        compute_major=compute_major,
        compute_minor=compute_minor,
        driver_cuda_major=cuda_major,
        driver_cuda_minor=cuda_minor,
    )
    return m.primary_tag


def resolve_torch_cuda_tag_candidates(
    cuda_major: int,
    cuda_minor: int,
    *,
    compute_major: int = 0,
    compute_minor: int = 0,
    gpu_name: str = "",
) -> list[str]:
    """返回按优先级排列的 CUDA 标签候选（主选 + 备选）。"""
    m = match_gpu(
        has_gpu=True,
        gpu_name=gpu_name,
        compute_major=compute_major,
        compute_minor=compute_minor,
        driver_cuda_major=cuda_major,
        driver_cuda_minor=cuda_minor,
    )
    tags = list(m.candidate_tags or [])
    if m.primary_tag and m.primary_tag not in tags:
        tags.insert(0, m.primary_tag)
    return tags


def plan_torch_install(*, force_detect: bool = False, device: str = "auto") -> TorchInstallPlan:
    """按设备偏好和驱动上限选择单一索引。修复时优先复用已经通过实测的构建。"""
    nv = detect_nvidia_gpu(force=force_detect)
    matched = match_gpu(
        has_gpu=bool(nv.available),
        gpu_name=nv.primary_name,
        compute_cap=nv.compute_cap,
        compute_major=nv.compute_major,
        compute_minor=nv.compute_minor,
        driver_version=nv.driver_version,
        driver_cuda=nv.cuda_version,
        driver_cuda_major=nv.cuda_major,
        driver_cuda_minor=nv.cuda_minor,
    )
    if device == "cpu" or not nv.available:
        forced_cuda = device == "cuda"
        return TorchInstallPlan(
            flavor="cpu",
            index_url=f"{PYTORCH_WHL_BASE}/cpu",
            reason="已选择 CPU" if device == "cpu" else nv.detail or "未检测到 NVIDIA GPU",
            nvidia=nv,
            match=matched,
            driver_ok=not forced_cuda,
            driver_hint="已指定 CUDA，但未检测到 NVIDIA GPU。请检查驱动。" if forced_cuda else "",
        )

    tag = matched.primary_tag
    if not matched.series:
        return TorchInstallPlan(
            flavor="cuda", nvidia=nv, match=matched, driver_ok=False,
            driver_hint=f"未识别 GPU 架构（{nv.display}），请复核显卡和驱动。",
        )
    reason = matched.summary or f"安装 CUDA 版 PyTorch（{tag}）"
    if matched.notes:
        reason = f"{reason}。{matched.notes}"
    return TorchInstallPlan(
        flavor="cuda",
        cuda_tag=tag,
        index_url=matched.primary_index_url,
        reason=reason,
        nvidia=nv,
        match=matched,
        candidate_tags=list(matched.candidate_tags),
        driver_ok=bool(matched.driver_ok_for_primary),
        driver_hint=matched.driver_hint or "",
    )


TORCH_SETUP_GUIDE = """用隔离环境的 python -V、struct.calcsize('P') * 8 和 pyvenv.cfg 核对实际 Python 版本与位数。优先使用 64 位 Python 3.12，支持 3.10–3.12。系统重装导致解释器失效时，先备份，再用 uv venv --allow-existing --python <原小版本> <原 .venv 目录> 恢复关联并复检。检查 uv、Windows VC++ x64，以及 Git 依赖所需的客户端。
优先使用项目 runtime/python 内的解释器。需要下载托管 Python 时仅为当前进程设置 UV_PYTHON_INSTALL_DIR 指向项目 runtime/python，UV_CACHE_DIR 指向 runtime/cache/uv，UV_PYTHON_INSTALL_MIRROR 使用 https://mirrors.nju.edu.cn/github-release/astral-sh/python-build-standalone 。尊重自定义源，权重优先魔搭 ModelScope，保留文件校验。下载前确认目标目录可写，有足够空间。
用 nvidia-smi 核对 GPU、计算能力和 CUDA Version / CUDA UMD Version。此值是驱动能力，选包无需另装 CUDA Toolkit。按设备和驱动选择单一 cuXXX 或 cpu，优先 https://mirror.sjtu.edu.cn/pytorch-wheels/<标签>，预解析时镜像缺包或网络异常再用 https://download.pytorch.org/whl/<同一标签>，按 https://pytorch.org/get-started/previous-versions/ 核对 torch 与 torchvision 组合。
先验证现有环境，能运行就保留。需要安装时先用 uv pip install --python <环境解释器> --dry-run --only-binary :all: --index-url <所选索引> torch torchvision 预解析。成功后去掉 --dry-run 安装同一组合，其他依赖另装，保留已验证的 torch、torchvision 版本。遇到权限、占用、网络、DLL 或 CUDA 错误时报告阶段、来源、目标路径、原始错误码和对应处理办法，隐藏令牌和密码。不要轮换多个 CUDA 包或擅自改装 CPU。
打印 torch.__version__、torchvision.__version__ 和 torch.version.cuda。使用 CUDA 时验证 torch.cuda.is_available() 并实际执行 (torch.ones(2, device='cuda') + 1).sum().item()，应得到 4。不可仅因 get_arch_list() 缺少完全相同的架构名判失败，sm_86 可用于 sm_89。最后用小图验证模型推理并报告实际设备。"""


def build_ai_setup_prompt(model_id: str, *, force_recreate: bool = False) -> str:
    """供 Python 调用方和桌面端共用相同的安装、复核原则。"""
    from core.matting.model_registry import get_model_info
    meta = get_model_info(model_id)
    if not meta:
        raise ValueError("未知抠图模型")
    rt = get_runtime_manager()
    plan = plan_torch_install(force_detect=True)
    return "\n".join([
        f"请协助配置 {meta.name} 的独立 uv 环境 {rt.model_venv_dir(model_id)}，不要修改系统环境。",
        "请先确认备份和重建范围。" if force_recreate else "优先增量修复，重建前先确认。",
        f"本机检测 {plan.nvidia.display}。自动模式新建建议 {plan.display}。",
        f"模型依赖 {' '.join(meta.env_packages)}",
        f"其他依赖镜像 {rt.get_pip_index_url() or '默认'}，GitHub 代理 {rt.get_github_proxy() or '直连'}。",
        TORCH_SETUP_GUIDE,
    ])


def _package_base_name(spec: str) -> str:
    """从 pip 规格提取包名：'torch==2.x' / 'torchvision>=0.1' → torch/torchvision。"""
    s = (spec or "").strip()
    if not s or s.startswith("git+") or "://" in s:
        return ""
    # 去掉 extras: package[extra]
    s = s.split("[", 1)[0]
    for sep in ("===", "==", ">=", "<=", "~=", "!=", ">", "<"):
        if sep in s:
            s = s.split(sep, 1)[0]
            break
    return s.strip().lower()


def split_torch_packages(packages: list[str]) -> tuple[list[str], list[str]]:
    """
    将依赖列表拆成 (torch 相关, 其余)。
    torch/torchvision/torchaudio 需走 PyTorch 官方 CUDA/CPU 索引。
    """
    torch_pkgs: list[str] = []
    rest: list[str] = []
    for p in packages:
        base = _package_base_name(p)
        if base in _TORCH_INDEX_PACKAGES:
            torch_pkgs.append(p)
        else:
            rest.append(p)
    return torch_pkgs, rest


@dataclass
class VcRedistInfo:
    """Windows VC++ 运行库检测结果（PyTorch 等原生扩展强依赖）。"""
    applicable: bool = False          # 非 Windows 为 False
    ok: bool = True                   # 是否足以加载常见原生扩展
    level: str = "ok"                 # ok / warn / bad / n/a
    msvcp140_version: str = ""
    vcruntime140_version: str = ""
    registry_version: str = ""
    detail: str = ""
    fix_hint: str = ""

    @property
    def display(self) -> str:
        if not self.applicable:
            return "无需检测（非 Windows）"
        parts = []
        if self.msvcp140_version:
            parts.append(f"msvcp140={self.msvcp140_version}")
        if self.vcruntime140_version:
            parts.append(f"vcruntime140={self.vcruntime140_version}")
        if self.registry_version:
            parts.append(f"注册表={self.registry_version}")
        ver = "  ·  ".join(parts) if parts else "未找到"
        return f"{self.detail}  ·  {ver}" if self.detail else ver


# ── 工具函数 ──

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_VER_NUM_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def _strip_ansi(text: str) -> str:
    if not text:
        return ""
    return _ANSI_RE.sub("", text)


def _parse_version_tuple(text: str) -> tuple[int, int, int] | None:
    """从 '14.51.36247.0' / '14.00.24215.1 built by: …' 解析 (major, minor, build)。"""
    if not text:
        return None
    m = _VER_NUM_RE.search(str(text))
    if not m:
        return None
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def _file_version(path: Path) -> str:
    """读取 Windows PE 文件版本字符串；失败返回空。优先 VS_FIXEDFILEINFO（与语言无关）。"""
    if not path.is_file():
        return ""
    try:
        import ctypes
        from ctypes import wintypes

        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [
                ("dwSignature", wintypes.DWORD),
                ("dwStrucVersion", wintypes.DWORD),
                ("dwFileVersionMS", wintypes.DWORD),
                ("dwFileVersionLS", wintypes.DWORD),
                ("dwProductVersionMS", wintypes.DWORD),
                ("dwProductVersionLS", wintypes.DWORD),
                ("dwFileFlagsMask", wintypes.DWORD),
                ("dwFileFlags", wintypes.DWORD),
                ("dwFileOS", wintypes.DWORD),
                ("dwFileType", wintypes.DWORD),
                ("dwFileSubtype", wintypes.DWORD),
                ("dwFileDateMS", wintypes.DWORD),
                ("dwFileDateLS", wintypes.DWORD),
            ]

        size = ctypes.windll.version.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return ""
        buf = ctypes.create_string_buffer(size)
        if not ctypes.windll.version.GetFileVersionInfoW(str(path), 0, size, buf):
            return ""
        lptr = ctypes.c_void_p()
        llen = wintypes.UINT()
        if ctypes.windll.version.VerQueryValueW(
            buf, "\\", ctypes.byref(lptr), ctypes.byref(llen),
        ):
            info = ctypes.cast(lptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
            major = (info.dwFileVersionMS >> 16) & 0xFFFF
            minor = info.dwFileVersionMS & 0xFFFF
            build = (info.dwFileVersionLS >> 16) & 0xFFFF
            rev = info.dwFileVersionLS & 0xFFFF
            return f"{major}.{minor}.{build}.{rev}"
    except Exception:
        pass
    return ""


def _vc_registry_version() -> str:
    """读取已安装 VC++ 2015–2022 x64 运行库注册表版本。"""
    if sys.platform != "win32":
        return ""
    try:
        import winreg
        for root, sub in (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\VisualStudio\14.0\VC\Runtimes\x64"),
        ):
            try:
                key = winreg.OpenKey(root, sub)
            except OSError:
                continue
            try:
                installed, _ = winreg.QueryValueEx(key, "Installed")
                if int(installed) != 1:
                    continue
                ver, _ = winreg.QueryValueEx(key, "Version")
                return str(ver).strip()
            finally:
                winreg.CloseKey(key)
    except Exception:
        pass
    return ""


def detect_vc_redist(*, force: bool = False) -> VcRedistInfo:
    """
    检测 Windows 系统 VC++ 运行库是否足以加载 PyTorch 等原生扩展。

    常见故障：注册表显示已装 14.4x/14.5x，但 System32 下 msvcp140.dll
    仍是 14.00.24215（VS2015 旧文件）→ import torch 报 WinError 1114 / c10.dll。
    """
    global _vc_redist_cache
    if not force and _vc_redist_cache is not None:
        return _vc_redist_cache

    info = VcRedistInfo()
    if sys.platform != "win32":
        info.applicable = False
        info.ok = True
        info.level = "n/a"
        info.detail = "非 Windows，跳过 VC++ 检测"
        _vc_redist_cache = info
        return info

    info.applicable = True
    sys32 = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    msvcp = sys32 / "msvcp140.dll"
    vcrun = sys32 / "vcruntime140.dll"
    info.msvcp140_version = _file_version(msvcp) or ("(缺失)" if not msvcp.is_file() else "(无法读取版本)")
    info.vcruntime140_version = _file_version(vcrun) or ("(缺失)" if not vcrun.is_file() else "(无法读取版本)")
    info.registry_version = _vc_registry_version()

    msvcp_t = _parse_version_tuple(info.msvcp140_version)
    vcrun_t = _parse_version_tuple(info.vcruntime140_version)
    reg_t = _parse_version_tuple(info.registry_version)

    fix = (
        "请安装或「修复」最新 Microsoft Visual C++ 2015–2022 Redistributable (x64)，"
        f"然后重启电脑。下载: {VC_REDIST_X64_URL}\n"
        f"说明: {VC_REDIST_HELP_URL}"
    )
    info.fix_hint = fix

    if not msvcp.is_file() or not vcrun.is_file() or msvcp_t is None or vcrun_t is None:
        info.ok = False
        info.level = "bad"
        info.detail = "未找到完整的 VC++ 运行库（msvcp140 / vcruntime140）"
        _vc_redist_cache = info
        return info

    # 注册表声称较新，但 System32 主 DLL 明显偏旧 → 典型「装了但文件被旧版覆盖/损坏」
    if reg_t and msvcp_t < _VC_MIN_WARN and reg_t >= _VC_MIN_OK:
        info.ok = False
        info.level = "bad"
        info.detail = (
            f"VC++ 运行库文件异常：注册表为 {info.registry_version}，"
            f"但 System32/msvcp140.dll 仅为 {info.msvcp140_version}（过旧/损坏）。"
            "会导致 PyTorch 加载 c10.dll 失败（WinError 1114）"
        )
        _vc_redist_cache = info
        return info

    lowest = min(msvcp_t, vcrun_t)
    if lowest < _VC_MIN_WARN:
        info.ok = False
        info.level = "bad"
        info.detail = (
            f"VC++ 运行库过旧（msvcp140={info.msvcp140_version}，"
            f"vcruntime140={info.vcruntime140_version}）。"
            "PyTorch 等原生扩展无法加载"
        )
        _vc_redist_cache = info
        return info

    if lowest < _VC_MIN_OK:
        info.ok = True  # 仍允许尝试，但提示升级
        info.level = "warn"
        info.detail = (
            f"VC++ 运行库偏旧（{info.msvcp140_version}），建议升级到最新 "
            "VC++ 2015–2022 x64 以避免 torch DLL 加载失败"
        )
        _vc_redist_cache = info
        return info

    info.ok = True
    info.level = "ok"
    info.detail = "VC++ 运行库正常"
    info.fix_hint = ""
    _vc_redist_cache = info
    return info


def classify_import_errors(error_text: str) -> str:
    """
    根据依赖 import 错误文本分类：
    dll / missing / network / other
    """
    t = (error_text or "").lower()
    if not t.strip():
        return "other"
    dll_markers = (
        "winerror 1114",
        "winerror 126",
        "winerror 127",
        "dll",
        "c10.dll",
        "dynamic link library",
        "动态链接库",
        "initialization routine",
        "初始化例程",
        "error loading",
        "not find specified module",
        "找不到指定的模块",
        "importerror: dll",
        "oserror: [winerror",
    )
    if any(m in t for m in dll_markers):
        return "dll"
    if "modulenotfounderror" in t or "no module named" in t:
        return "missing"
    net_markers = (
        "timed out",
        "timeout",
        "connection",
        "network",
        "name or service not known",
        "temporary failure",
        "proxy",
        "ssl",
        "403",
        "404",
        "http",
    )
    if any(m in t for m in net_markers):
        return "network"
    return "other"


def format_env_failure_hint(
    *,
    fail_kind: str = "",
    detail: str = "",
    missing: list[str] | None = None,
    vc: VcRedistInfo | None = None,
) -> str:
    """生成面向用户的失败后续建议（避免一律「请检查网络」）。"""
    kind = (fail_kind or "").lower()
    detail_l = (detail or "").lower()
    if not kind:
        kind = classify_import_errors(detail)
    if vc is None and sys.platform == "win32":
        try:
            vc = detect_vc_redist()
        except Exception:
            vc = None

    # 系统运行库 / DLL 加载问题（不是缺包、也不优先归咎网络）
    if kind == "dll" or (vc and vc.applicable and not vc.ok):
        lines = [
            "原因更像是 DLL / 系统运行库加载失败，而不是网络或包装失败。",
        ]
        if "c10" in detail_l or "torch" in detail_l or kind == "dll":
            lines.append(
                "常见表现：依赖已安装，但 import torch 时 c10.dll 初始化失败（WinError 1114）。"
            )
        if vc and vc.applicable and not vc.ok:
            lines.append(vc.detail)
            lines.append(
                "处理：安装或「修复」Microsoft Visual C++ 2015–2022 Redistributable (x64)，"
                "重启电脑后，再点「创建/修复环境」做校验（通常无需重新下载依赖）。"
            )
            lines.append(f"下载: {VC_REDIST_X64_URL}")
        else:
            if vc and vc.applicable and vc.ok:
                lines.append(
                    f"当前 VC++ 检测为正常（{vc.msvcp140_version or '已安装'}）。"
                    "若仍失败，可尝试：1) 再修复一次 VC++ 并重启；"
                    "2) 暂时排除杀毒对 runtime/envs 的拦截；"
                    "3) 「强制重建环境」重装 torch。"
                )
            else:
                lines.append(
                    "处理：修复 VC++ 2015–2022 x64 运行库并重启；"
                    "仍失败可强制重建环境或检查杀毒软件。"
                )
                lines.append(f"下载: {VC_REDIST_X64_URL}")
        return "\n".join(lines)

    if kind == "network":
        return (
            "原因更像是网络或镜像源不可达。\n"
            "请检查网络，或到「开发环境」更换 PyPI 镜像后再点「创建/修复环境」。"
        )

    if kind == "missing" or missing:
        miss = ", ".join(missing or [])
        extra = f"（缺少: {miss}）" if miss else ""
        return (
            f"依赖包未安装完整{extra}。\n"
            "请检查网络/镜像后点击「创建/修复环境」重试；"
            "若反复失败，可尝试「强制重建环境」。"
        )

    return (
        "环境未就绪。请根据上方错误详情处理：\n"
        "· 若含 WinError 1114 / c10.dll / DLL → 修复 VC++ 运行库并重启\n"
        "· 若含网络/超时/HTTP → 检查网络或更换镜像\n"
        "· 若含 No module named → 再点「创建/修复环境」补装依赖"
    )


def refresh_process_path() -> str:
    """
    将系统/用户 PATH（Windows 注册表）合并回当前进程 os.environ['PATH']。

    用户在 PixelFlow 运行期间安装 Git / Python / uv 后，安装器会更新注册表 PATH，
    但本进程仍持有启动时的旧 PATH，导致 shutil.which 与子进程找不到新装工具。
    重新检测 / 创建环境前调用本函数，无需重启应用。
    """
    current = os.environ.get("PATH", "") or ""
    blocks: list[str] = []
    if sys.platform == "win32":
        try:
            import winreg
            for root, subkey in (
                (
                    winreg.HKEY_LOCAL_MACHINE,
                    r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment",
                ),
                (winreg.HKEY_CURRENT_USER, r"Environment"),
            ):
                try:
                    with winreg.OpenKey(root, subkey) as key:
                        val, _ = winreg.QueryValueEx(key, "Path")
                        if val:
                            blocks.append(str(val))
                except OSError:
                    pass
        except Exception:
            pass
    # 注册表在前（含新装路径），当前进程 PATH 在后（保留运行期注入）
    blocks.append(current)
    merged: list[str] = []
    seen: set[str] = set()
    for block in blocks:
        for part in str(block).split(os.pathsep):
            p = part.strip().strip('"')
            if not p:
                continue
            key = p.lower()
            if key in seen:
                continue
            seen.add(key)
            merged.append(p)
    new_path = os.pathsep.join(merged)
    os.environ["PATH"] = new_path
    return new_path


def ensure_exe_dir_on_path(exe: str | Path | None) -> str:
    """
    将可执行文件所在目录前置到进程 PATH。
    用于经固定路径找到 git/uv 后，让后续 shutil.which / uv 子进程也能解析到同名命令。
    """
    if not exe:
        return os.environ.get("PATH", "") or ""
    try:
        d = str(Path(exe).resolve().parent)
    except Exception:
        try:
            d = str(Path(str(exe)).parent)
        except Exception:
            return os.environ.get("PATH", "") or ""
    if not d or not Path(d).is_dir():
        return os.environ.get("PATH", "") or ""
    cur = os.environ.get("PATH", "") or ""
    parts = [p for p in cur.split(os.pathsep) if p.strip()]
    if any(p.lower() == d.lower() for p in parts):
        return cur
    new_path = d + os.pathsep + cur
    os.environ["PATH"] = new_path
    return new_path


def _run(
    args: list[str],
    *,
    timeout: int | None = 120,
    cwd: str | Path | None = None,
    env: dict | None = None,
) -> subprocess.CompletedProcess:
    creationflags = 0
    if sys.platform == "win32":
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    full_env = os.environ.copy()
    if env:
        # 调用方 env 覆盖同名键；但 PATH 若调用方未提供，保留已刷新的进程 PATH
        full_env.update(env)
    # 避免 uv/python 输出被系统代码页/颜色码搞乱
    full_env.setdefault("PYTHONUTF8", "1")
    full_env.setdefault("PYTHONIOENCODING", "utf-8")
    full_env.setdefault("PYTHONWARNINGS", "ignore")
    full_env.setdefault("NO_COLOR", "1")
    full_env.setdefault("TERM", "dumb")
    full_env.setdefault("CLICOLOR", "0")
    full_env.setdefault("CLICOLOR_FORCE", "0")
    # 减少用户 site-packages / conda hook 干扰隔离环境探测
    full_env.setdefault("PYTHONNOUSERSITE", "1")
    return subprocess.run(
        args,
        # 探测、安装子进程不得继承宿主正在读取的 JSONL 管道。
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        cwd=str(cwd) if cwd else None,
        env=full_env,
        creationflags=creationflags,
    )


def _rmtree_retry(path: Path, attempts: int = 5, delay: float = 0.8) -> bool:
    """
    稳健删除目录：Windows 下 venv 文件常被杀软实时扫描 / 残留子进程 /
    资源管理器短暂占用，shutil.rmtree(ignore_errors=True) 会静默留下残目录，
    导致后续 `uv venv` 报 "A directory already exists"。
    多次重试并清除只读属性。仍失败时保留具体的文件路径和系统错误码。
    """
    first_error = None

    def _on_error(func, p, _exc):
        nonlocal first_error
        try:
            os.chmod(p, stat.S_IWRITE)
            func(p)
        except FileNotFoundError:
            return
        except OSError as exc:
            first_error = first_error or exc

    kwargs: dict = {}
    if sys.version_info >= (3, 12):
        kwargs["onexc"] = _on_error
    else:
        kwargs["onerror"] = _on_error

    for i in range(max(1, attempts)):
        first_error = None
        try:
            shutil.rmtree(path, **kwargs)
        except FileNotFoundError:
            return True
        except OSError as exc:
            first_error = first_error or exc
        try:
            path.stat()
        except FileNotFoundError:
            return True
        except OSError as exc:
            first_error = first_error or exc
        if i < attempts - 1:
            time.sleep(delay)
    if first_error:
        raise RuntimeError(describe_error(first_error, path=path, action="清理隔离环境失败")) from first_error
    raise RuntimeError(f"清理后隔离目录仍存在，请检查是否有其他进程正在写入。\n{path}")


def _normalize_check_names(packages: list[str] | None) -> list[str]:
    """把注册表/安装规格统一成用于检测的逻辑名。"""
    out: list[str] = []
    seen: set[str] = set()
    for pkg in packages or []:
        raw = (pkg or "").strip()
        if not raw:
            continue
        if raw.startswith("git+") or "github.com" in raw or raw.endswith(".git"):
            # 包含代理前缀和固定提交的 Git 依赖，例如 BEN3.git@<sha>。
            name = raw.split(".git@", 1)[0].rstrip("/").rsplit("/", 1)[-1].removesuffix(".git").lower()
        else:
            name = _package_base_name(raw.split("@")[0].split(";")[0])
        key = name.lower()
        if key in ("pillow", "pil"):
            name = "pillow"
            key = "pillow"
        if not name or key in seen:
            continue
        seen.add(key)
        out.append(name)
    return out


def _import_name_for(pkg: str) -> str:
    import_map = {
        "pillow": "PIL",
        "pil": "PIL",
        "opencv-python": "cv2",
        "opencv-python-headless": "cv2",
        "cv2": "cv2",
        "pytorch": "torch",
        "ben2": "ben2",
        "huggingface_hub": "huggingface_hub",
        "huggingface-hub": "huggingface_hub",
        "safetensors": "safetensors",
        "modelscope": "modelscope",
        "torchvision": "torchvision",
        "torch": "torch",
        "einops": "einops",
        "timm": "timm",
        "numpy": "numpy",
        "kornia": "kornia",
        "transformers": "transformers",
    }
    return import_map.get(pkg.lower(), pkg.replace("-", "_"))


# 进程内探测缓存，避免 UI 反复起子进程
_python_probe_cache: dict[str, PythonInfo | None] = {}
_uv_probe_cache: dict[str, UvInfo] = {}
_vc_redist_cache: VcRedistInfo | None = None


def _probe_python(exe: str | Path, *, use_cache: bool = True) -> PythonInfo | None:
    exe = str(exe)
    if not exe:
        return None
    try:
        key = str(Path(exe).resolve()).lower()
    except Exception:
        key = exe.lower()
    if use_cache and _python_probe_cache.get(key):
        return _python_probe_cache[key]
    _python_probe_cache.pop(key, None)
    if not Path(exe).exists():
        return None
    code = (
        "import sys,struct;"
        "print(sys.version.split()[0]);"
        "print(sys.version_info.major);"
        "print(sys.version_info.minor);"
        "print(struct.calcsize('P')*8)"
    )
    info = None
    try:
        r = _run([exe, "-c", code], timeout=8)
        if r.returncode == 0:
            lines = [ln.strip() for ln in (r.stdout or "").splitlines() if ln.strip()]
            if len(lines) >= 4:
                major, minor, bits = int(lines[1]), int(lines[2]), int(lines[3])
                info = PythonInfo(
                    path=str(Path(exe).resolve()),
                    version=lines[0],
                    major=major,
                    minor=minor,
                    executable_ok=True,
                    is_64bit=bits >= 64,
                )
    except Exception:
        info = None
    if info:
        _python_probe_cache[key] = info
    return info


def _probe_uv(exe: str | Path, *, use_cache: bool = True, strict: bool = False) -> UvInfo | None:
    """安装时强制重探并保留执行错误，普通发现时跳过不可用的候选项。"""
    try:
        path = Path(exe).resolve()
        key = str(path).lower()
        if not path.is_file():
            _uv_probe_cache.pop(key, None)
            if not strict:
                return None
            raise FileNotFoundError(f"未找到 uv 可执行文件 {path}")
        if use_cache and not strict and key in _uv_probe_cache:
            return _uv_probe_cache[key]
        _uv_probe_cache.pop(key, None)
        result = _run([str(path), "--version"], timeout=15)
        version = (result.stdout or result.stderr or "").strip()
        if result.returncode != 0:
            detail = safe_text(result.stderr or result.stdout or "没有输出", limit=1024)
            raise RuntimeError(f"退出码 {result.returncode}，{detail}")
        if not re.match(r"^uv \d+\.\d+\.\d+\b", version):
            raise RuntimeError(f"版本输出异常，{safe_text(version or '没有输出', limit=256)}")
        info = UvInfo(path=str(path), version=safe_text(version.splitlines()[0], limit=256), found=True)
        if not strict:
            _uv_probe_cache[key] = info
        return info
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        if strict:
            raise RuntimeError(describe_error(exc, path=exe, action="执行 uv --version 失败")) from exc
        return None


# 版本、大小与 SHA-256 必须一起更新。摘要来自 PyPI 发布元数据和 GitHub Release 的
# .sha256 文件，不从当前下载镜像获取。wheel 和 ZIP 内的 uv.exe 完全相同。
_UV_VERSION = "0.13.10"
_UV_WHEEL = (
    "/packages/cf/e4/d0704c116ada58e8450890e2defaaf2f07e8d264cf94669210e0823fbcb2/"
    f"uv-{_UV_VERSION}-py3-none-win_amd64.whl"
)
_UV_WHEEL_CHECK = (15736046, "d87b9cf8165f2b3cc596e856b5bf794da9cfad6d1b110ca9d87eed42a15b3684")
_UV_ZIP = f"https://github.com/astral-sh/uv/releases/download/{_UV_VERSION}/uv-x86_64-pc-windows-msvc.zip"
_UV_ZIP_CHECK = (15641577, "297b3881fe1adfb922becc2c1613202abb41dc83ea5ff43d472aa087ca1f8683")


class _UvDownloadError(RuntimeError):
    """仅下载源或内容错误时换源，避免本地权限、磁盘或执行错误触发重复下载。"""


def _download_uv(url: str, dest: Path, check: tuple[int, str], report: Callable[[int], None]):
    expected, sha256 = check
    digest = hashlib.sha256()
    received = 0
    deadline = time.monotonic() + 300
    request = urllib.request.Request(url, headers={"User-Agent": "PixelFlow-uv-installer/1"})
    try:
        response = urllib.request.urlopen(request, timeout=30)
    except urllib.error.HTTPError as exc:
        exc.close()
        raise _UvDownloadError(f"HTTP {exc.code}") from None
    except TimeoutError:
        raise _UvDownloadError("连接超时（timeout）") from None
    except (OSError, HTTPException, ValueError) as exc:
        raise _UvDownloadError(safe_text(exc)) from exc
    with response, dest.open("wb") as out:
        if not response.geturl().lower().startswith("https://"):
            raise _UvDownloadError("下载被重定向到非 HTTPS 地址")
        if "text/html" in response.headers.get("Content-Type", "").lower():
            raise _UvDownloadError("收到 HTML 网页，请检查网络登录或镜像代理")
        length = response.headers.get("Content-Length")
        if length and length.strip() != str(expected):
            raise _UvDownloadError(f"响应长度异常，预期 {expected} 字节，实际 {safe_text(length, 40)}")
        while True:
            if time.monotonic() > deadline:
                raise _UvDownloadError("下载超过 300 秒")
            try:
                chunk = response.read(256 * 1024)
            except (OSError, HTTPException) as exc:
                raise _UvDownloadError(f"接收 {received} 字节后中断，{safe_text(exc)}") from exc
            if not chunk:
                break
            if not received and not chunk.startswith(b"PK\x03\x04"):
                raise _UvDownloadError("响应缺少 ZIP 文件头，可能返回了网页或代理提示")
            received += len(chunk)
            if received > expected:
                raise _UvDownloadError(f"下载超过预期大小 {expected} 字节")
            out.write(chunk)
            digest.update(chunk)
            report(received)
    if received != expected:
        raise _UvDownloadError(f"下载不完整，预期 {expected} 字节，实际 {received}")
    if digest.hexdigest() != sha256:
        raise _UvDownloadError(f"SHA-256 校验失败，预期 {sha256}，实际 {digest.hexdigest()}")


def _extract_uv(archive: Path, executable: Path):
    """只读取唯一 uv.exe，兼容 wheel 脚本目录和 ZIP 子目录，绝不按压缩包路径写文件。"""
    with zipfile.ZipFile(archive) as package:
        matches = [entry for entry in package.infolist()
                   if entry.filename.replace("\\", "/").split("/")[-1].lower() == "uv.exe"]
        if len(matches) != 1:
            raise ValueError(f"压缩包需包含唯一的 uv.exe，实际找到 {len(matches)} 个")
        entry = matches[0]
        name = entry.filename.replace("\\", "/")
        if (":" in name or any(part in {"", ".", ".."} for part in name.split("/"))
                or stat.S_ISLNK(entry.external_attr >> 16) or not 0 < entry.file_size < 64 * 1024 * 1024):
            raise ValueError(f"uv.exe 路径、类型或大小异常，{safe_text(name, 200)}")
        with package.open(entry) as src, executable.open("xb") as dst:
            shutil.copyfileobj(src, dst)


_git_cache: GitInfo | None = None
_git_probe_cache: dict[str, GitInfo | None] = {}


def _normalize_github_proxy(proxy: str) -> str:
    """规范化代理前缀：去空白；非空时保证以 / 结尾。"""
    p = (proxy or "").strip()
    if not p:
        return ""
    if not p.endswith("/"):
        p += "/"
    return p


def rewrite_github_url(url: str, proxy: str = "") -> str:
    """
    将 GitHub URL 改写为经代理访问的形式（前缀模式）。

    - 空 proxy：原样返回
    - ghfast / ghproxy 等：``{proxy}https://github.com/...``
    - gitclone：``https://gitclone.com/github.com/...``（特判）
    - 已带当前代理前缀：不重复叠加
    """
    raw = (url or "").strip()
    if not raw:
        return raw
    proxy = _normalize_github_proxy(proxy)
    if not proxy:
        return raw

    # 拆分 pip 的 git+ 前缀
    git_prefix = ""
    body = raw
    if body.lower().startswith("git+"):
        git_prefix = body[:4]  # git+
        body = body[4:]

    lower = body.lower()
    # 已是经代理改写过的地址
    if lower.startswith(proxy.lower()):
        return raw
    # 已含常见代理前缀（防止重复套娃）
    for known in (
        "https://ghfast.top/",
        "http://ghfast.top/",
        "https://mirror.ghproxy.com/",
        "https://ghproxy.com/",
        "https://ghproxy.net/",
        "https://gitclone.com/",
    ):
        if lower.startswith(known):
            return raw

    # gitclone：https://gitclone.com/github.com/user/repo.git
    if "gitclone.com" in proxy.lower():
        m = re.match(
            r"^(https?://)(github\.com/)(.+)$",
            body,
            flags=re.IGNORECASE,
        )
        if not m:
            return raw
        rewritten = f"https://gitclone.com/github.com/{m.group(3)}"
        return f"{git_prefix}{rewritten}"

    # 通用前缀：proxy + 完整 https URL
    if re.match(r"^https?://(www\.)?github\.com/", body, flags=re.IGNORECASE):
        # 统一成 https://github.com/...
        body_norm = re.sub(
            r"^https?://(www\.)?github\.com/",
            "https://github.com/",
            body,
            count=1,
            flags=re.IGNORECASE,
        )
        return f"{git_prefix}{proxy}{body_norm}"

    return raw


def rewrite_git_package_specs(packages: list[str], proxy: str = "") -> list[str]:
    """对依赖规格中的 GitHub git+/https 地址应用代理改写。"""
    proxy = _normalize_github_proxy(proxy)
    if not proxy:
        return list(packages)
    out: list[str] = []
    for p in packages:
        s = (p or "").strip()
        if not s:
            continue
        if s.lower().startswith("git+") or "github.com" in s.lower():
            out.append(rewrite_github_url(s, proxy))
        else:
            out.append(s)
    return out


def packages_need_git(packages: list[str] | None) -> bool:
    """依赖列表是否包含需 git 客户端克隆的规格。"""
    for p in packages or []:
        s = (p or "").strip().lower()
        if s.startswith("git+") or s.endswith(".git"):
            return True
    return False


def github_proxy_env(proxy: str = "") -> dict[str, str]:
    """
    为子进程构造临时 git insteadOf 环境变量，不修改用户全局 ~/.gitconfig。
    使 git clone https://github.com/... 自动走代理前缀。
    """
    proxy = _normalize_github_proxy(proxy)
    if not proxy:
        return {}
    # gitclone 已在 URL 层特判，insteadOf 用通用前缀即可覆盖直连
    if "gitclone.com" in proxy.lower():
        # url.https://gitclone.com/github.com/.insteadOf = https://github.com/
        key = "url.https://gitclone.com/github.com/.insteadOf"
        val = "https://github.com/"
    else:
        # url.https://ghfast.top/https://github.com/.insteadOf = https://github.com/
        key = f"url.{proxy}https://github.com/.insteadOf"
        val = "https://github.com/"
    return {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": key,
        "GIT_CONFIG_VALUE_0": val,
    }


def _probe_git(exe: str | Path, *, use_cache: bool = True) -> GitInfo | None:
    exe = str(exe or "").strip()
    if not exe:
        return None
    try:
        key = str(Path(exe).resolve()).lower()
    except Exception:
        key = exe.lower()
    if use_cache and key in _git_probe_cache:
        return _git_probe_cache[key]
    # which 结果可能无完整路径存在性；仍尝试 --version
    info = None
    try:
        r = _run([exe, "--version"], timeout=8)
        if r.returncode == 0:
            ver = (r.stdout or r.stderr or "").strip()
            # "git version 2.45.1.windows.1" → 保留整行，便于诊断
            try:
                resolved = str(Path(exe).resolve()) if Path(exe).exists() else exe
            except Exception:
                resolved = exe
            info = GitInfo(path=resolved, version=ver, found=True)
    except Exception:
        info = None
    _git_probe_cache[key] = info
    return info


def detect_git(*, force: bool = False) -> GitInfo:
    """
    检测本机 git 客户端。
    force=True 时先刷新进程 PATH（拾取刚安装的 Git），并跳过 probe 缓存。
    找到后会把 git 目录注入 PATH，供后续 uv/git 子进程使用。
    """
    global _git_cache
    if not force and _git_cache is not None:
        return _git_cache

    if force:
        refresh_process_path()
        _git_probe_cache.clear()

    candidates: list[str] = []
    which = shutil.which("git")
    if which:
        candidates.append(which)
    # Windows 上 where.exe 有时比 shutil.which 更能反映刷新后的 PATH
    if sys.platform == "win32":
        try:
            r = _run(
                ["where.exe", "git"],
                timeout=5,
            )
            if r.returncode == 0:
                for line in (r.stdout or "").splitlines():
                    p = line.strip().strip('"')
                    if p and p.lower().endswith("git.exe") and p not in candidates:
                        candidates.append(p)
        except Exception:
            pass

    if sys.platform == "win32":
        pf = os.environ.get("ProgramFiles", r"C:\Program Files")
        pf86 = os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")
        local = os.environ.get("LOCALAPPDATA", "")
        user = os.environ.get("USERPROFILE", "")
        for base in (pf, pf86, local, user):
            if not base:
                continue
            for rel in (
                r"Git\cmd\git.exe",
                r"Git\bin\git.exe",
                r"Programs\Git\cmd\git.exe",
                r"Programs\Git\bin\git.exe",
                r"AppData\Local\Programs\Git\cmd\git.exe",
                r"AppData\Local\Programs\Git\bin\git.exe",
            ):
                p = str(Path(base) / rel)
                if p not in candidates:
                    candidates.append(p)

    for c in candidates:
        try:
            cp = Path(c)
            # 绝对路径且文件不存在则跳过；命令名（git）仍交给 _probe_git
            if cp.is_absolute() and not cp.is_file():
                continue
        except Exception:
            pass
        info = _probe_git(c, use_cache=not force)
        if info and info.found:
            # 注入 PATH，保证 uv pip install git+https 能找到 git 命令
            ensure_exe_dir_on_path(info.path)
            try:
                parent = Path(info.path).resolve().parent
                for sib in (
                    parent.parent / "bin" / "git.exe",
                    parent.parent / "cmd" / "git.exe",
                ):
                    if sib.is_file():
                        ensure_exe_dir_on_path(sib)
            except Exception:
                pass
            _git_cache = info
            return info

    info = GitInfo(found=False)
    _git_cache = info
    return info


def _settings_path() -> Path:
    if path := getattr(config,"RUNTIME_SETTINGS_PATH",None):
        path.parent.mkdir(parents=True,exist_ok=True)
        return path
    p = Path(config.RUNTIME_DIR)
    p.mkdir(parents=True, exist_ok=True)
    return p / "runtime_settings.json"


def _venv_abi(venv: Path) -> tuple[int, int] | None:
    """读取创建 venv 时的 Python 小版本。重装后同路径解释器的 ABI 可能已改变。"""
    try:
        contents = (venv / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    match = re.search(r"^version(?:_info)?\s*=\s*(\d+)\.(\d+)", contents, re.M)
    return (int(match.group(1)), int(match.group(2))) if match else None


class RuntimeManager:
    """
    管理：
    - 系统可用的基础 Python（用于 uv venv）
    - uv 可执行文件（PATH / 项目内 runtime/uv）
    - 每个模型独立的 venv：runtime/envs/<model_id>/.venv
    """

    # 模型环境最低 Python（与注册表可再收紧）
    DEFAULT_PY_MIN = (3, 10)
    DEFAULT_PY_MAX = (3, 12)  # 含 3.12；3.13 部分 AI 轮子可能未就绪

    def __init__(self):
        self._lock = threading.Lock()
        self._settings = self._load_settings()
        self._busy_lock = threading.Lock()
        self._busy = False
        # UI 友好缓存
        self._py_list_cache: list[PythonInfo] | None = None
        self._uv_cache: UvInfo | None = None
        self._git_cache: GitInfo | None = None
        self._env_status_cache: dict[str, ModelEnvStatus] = {}
        # 最近一次 ensure_model_env 的 torch 安装方案（写入 env_meta）
        self._last_torch_plan: TorchInstallPlan | None = None

    # ── 配置 ──
    def _load_settings(self) -> dict:
        path = _settings_path()
        if path.is_file():
            try:
                return json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {
            "python_path": "",
            "uv_path": "",
            "pip_index_url": DEFAULT_PIP_INDEX_URL,
            "github_proxy": DEFAULT_GITHUB_PROXY,
        }

    def save_settings(self):
        path = _settings_path()
        path.write_text(
            json.dumps(self._settings, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_saved_python_path(self) -> str:
        return str(self._settings.get("python_path", "") or "")

    def set_python_path(self, path: str):
        self._settings["python_path"] = path.strip()
        self.save_settings()
        self.invalidate_caches(pythons=True)

    def get_saved_uv_path(self) -> str:
        return str(self._settings.get("uv_path", "") or "")

    def set_uv_path(self, path: str):
        self._settings["uv_path"] = path.strip()
        self.save_settings()
        self.invalidate_caches(uv=True)

    def get_pip_index_url(self) -> str:
        """
        返回安装依赖时使用的 PyPI 索引 URL。
        空字符串表示不附加 -i（走 uv/pip 默认源）。
        未配置时默认清华源。
        """
        if "pip_index_url" not in self._settings:
            return DEFAULT_PIP_INDEX_URL
        return str(self._settings.get("pip_index_url", "") or "").strip()

    def set_pip_index_url(self, url: str):
        self._settings["pip_index_url"] = (url or "").strip()
        self.save_settings()

    def pip_index_args(self) -> list[str]:
        """供 `uv pip install` 使用的索引参数，如 ['-i', 'https://…/simple']。"""
        url = self.get_pip_index_url()
        if not url:
            return []
        return ["-i", url]

    def get_github_proxy(self) -> str:
        """
        返回 GitHub 访问代理前缀。
        空字符串表示直连 GitHub；键缺失时使用应用默认加速站。
        """
        if "github_proxy" not in self._settings:
            return DEFAULT_GITHUB_PROXY
        return _normalize_github_proxy(
            str(self._settings.get("github_proxy", "") or "")
        )

    def set_github_proxy(self, proxy: str):
        # 持久化时保留用户输入形态；读取时再规范化
        self._settings["github_proxy"] = (proxy or "").strip()
        self.save_settings()

    def rewrite_github_url(self, url: str) -> str:
        """按当前设置改写 GitHub URL。"""
        return rewrite_github_url(url, self.get_github_proxy())

    def rewrite_git_package_specs(self, packages: list[str]) -> list[str]:
        """按当前代理改写依赖中的 GitHub 地址。"""
        return rewrite_git_package_specs(packages, self.get_github_proxy())

    def git_proxy_env(self) -> dict[str, str]:
        """安装 git 依赖时注入的临时 insteadOf 环境变量。"""
        return github_proxy_env(self.get_github_proxy())

    def resolve_git(self, *, force: bool = False) -> GitInfo:
        """
        检测本机 Git（带实例缓存）。
        force=True：刷新系统 PATH + 清空缓存后重探，供「重新检测」与创建环境使用。
        """
        global _git_cache
        if force:
            self._git_cache = None
            _git_cache = None
            _git_probe_cache.clear()
        if self._git_cache is not None and not force:
            # 缓存命中时仍确保 git 目录在 PATH（供后续子进程）
            if self._git_cache.found and self._git_cache.path:
                ensure_exe_dir_on_path(self._git_cache.path)
            return self._git_cache
        info = detect_git(force=force)
        self._git_cache = info
        return info

    def invalidate_caches(
        self,
        *,
        pythons: bool = False,
        uv: bool = False,
        env: str | bool = False,
        vc: bool = False,
        git: bool = False,
        all_: bool = False,
    ):
        """清除探测缓存。env=True 清全部模型；env='ben2' 清指定模型。"""
        global _vc_redist_cache, _git_cache, _git_probe_cache, _uv_probe_cache, _python_probe_cache
        if all_ or pythons:
            self._py_list_cache = None
            _python_probe_cache.clear()
        if all_ or uv:
            self._uv_cache = None
            _uv_probe_cache.clear()
        if all_ or git:
            self._git_cache = None
            _git_cache = None
            _git_probe_cache.clear()
        if all_ or vc:
            _vc_redist_cache = None
        if all_ or env is True:
            self._env_status_cache.clear()
        elif isinstance(env, str) and env:
            self._env_status_cache.pop(env, None)
            # 也清带 packages 的复合 key
            for k in list(self._env_status_cache.keys()):
                if k.startswith(env + "|"):
                    self._env_status_cache.pop(k, None)

    def get_vc_redist(self, *, force: bool = False) -> VcRedistInfo:
        """Windows VC++ 运行库检测（带缓存）。"""
        return detect_vc_redist(force=force)

    @property
    def is_busy(self) -> bool:
        return self._busy

    # ── 路径 ──
    def runtime_root(self) -> Path:
        root = Path(config.RUNTIME_DIR)
        root.mkdir(parents=True, exist_ok=True)
        return root

    def envs_root(self) -> Path:
        root = Path(config.RUNTIME_ENVS_DIR)
        root.mkdir(parents=True, exist_ok=True)
        return root

    def model_env_dir(self, model_id: str) -> Path:
        return self.envs_root() / model_id

    def model_venv_dir(self, model_id: str) -> Path:
        return self.model_env_dir(model_id) / ".venv"

    def model_python(self, model_id: str) -> Path | None:
        venv = self.model_venv_dir(model_id)
        if sys.platform == "win32":
            py = venv / "Scripts" / "python.exe"
        else:
            py = venv / "bin" / "python"
        return py if py.is_file() else None

    def bundled_uv_path(self) -> Path:
        name = "uv.exe" if sys.platform == "win32" else "uv"
        return Path(config.RUNTIME_UV_DIR) / name

    # ── Python 发现 ──
    def discover_pythons(self, *, force: bool = False, deep: bool = False) -> list[PythonInfo]:
        """
        扫描本机可用的 Python 解释器（去重，带缓存）。
        deep=False：快速路径（PATH + py -0p + 少量固定目录），供 UI 使用。
        deep=True：额外浅扫常见安装目录（仍避免全盘 rglob）。
        """
        if not force and self._py_list_cache is not None:
            return list(self._py_list_cache)

        # 同一工作区自带的 uv CPython 优先于系统 PATH 和开发进程的解释器。
        # 明确保存的选择仍由 resolve_base_python 优先处理。
        portable = self.runtime_root() / "python"
        candidates: list[str] = []
        if sys.platform == "win32" and portable.is_dir():
            local = []
            for exe in portable.glob("cpython-3.12.*-windows-x86_64-none/python.exe"):
                version = re.fullmatch(r"cpython-3\.12\.(\d+)-windows-x86_64-none", exe.parent.name)
                if version and exe.is_file() and exe.resolve().is_relative_to(portable.resolve()):
                    local.append((int(version[1]), str(exe)))
            candidates.extend(path for _, path in sorted(local, reverse=True))
        saved = self.get_saved_python_path()
        if saved:
            candidates.append(saved)

        # 当前进程（开发模式有用；frozen 时是 exe 本身，通常不是 CPython）
        if not getattr(sys, "frozen", False):
            candidates.append(sys.executable)

        for name in ("python", "python3"):
            p = shutil.which(name)
            if p:
                candidates.append(p)

        if sys.platform == "win32":
            py_launcher = shutil.which("py")
            if py_launcher:
                try:
                    r = _run([py_launcher, "-0p"], timeout=8)
                    for line in (r.stdout or "").splitlines():
                        m = re.search(r"([A-Za-z]:\\[^\s]+\.exe)", line)
                        if m:
                            candidates.append(m.group(1))
                        else:
                            parts = line.strip().split()
                            if parts and parts[-1].lower().endswith(".exe"):
                                candidates.append(parts[-1])
                except Exception:
                    pass

            # 固定浅路径（不 rglob，避免扫到巨大 Anaconda 树卡死 UI）
            local = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Python"
            if local.is_dir():
                for child in local.iterdir():
                    pe = child / "python.exe"
                    if pe.is_file():
                        candidates.append(str(pe))
            for pe in (
                Path(r"C:\Python312\python.exe"),
                Path(r"C:\Python311\python.exe"),
                Path(r"C:\Python310\python.exe"),
                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Python312" / "python.exe",
            ):
                if pe.is_file():
                    candidates.append(str(pe))

            if deep:
                # 可选：只扫一层 conda/envs 名称，不递归整棵树
                for root in (
                    Path(r"D:\anaconda3"),
                    Path(r"C:\anaconda3"),
                    Path(os.environ.get("USERPROFILE", "")) / "anaconda3",
                    Path(os.environ.get("USERPROFILE", "")) / "miniconda3",
                ):
                    pe = root / "python.exe"
                    if pe.is_file():
                        candidates.append(str(pe))
                    envs = root / "envs"
                    if envs.is_dir():
                        try:
                            for env_dir in envs.iterdir():
                                epy = env_dir / "python.exe"
                                if epy.is_file():
                                    candidates.append(str(epy))
                        except Exception:
                            pass

        seen: set[str] = set()
        result: list[PythonInfo] = []
        for c in candidates:
            try:
                key = str(Path(c).resolve()).lower()
            except Exception:
                key = c.lower()
            if key in seen:
                continue
            seen.add(key)
            # 跳过本项目 runtime venv
            if "\\runtime\\envs\\" in key or "/runtime/envs/" in key:
                continue
            info = _probe_python(c)
            if info and info.executable_ok:
                if "runtime" in Path(info.path).parts and "envs" in Path(info.path).parts:
                    continue
                result.append(info)

        result.sort(key=lambda x: (Path(x.path).is_relative_to(portable), x.major, x.minor), reverse=True)
        self._py_list_cache = list(result)
        return list(result)

    def resolve_base_python(
        self,
        min_ver: tuple[int, int] | None = None,
        max_ver: tuple[int, int] | None = None,
    ) -> PythonInfo | None:
        """选取用于创建 uv 环境的基础 Python"""
        min_ver = min_ver or self.DEFAULT_PY_MIN
        max_ver = max_ver or self.DEFAULT_PY_MAX

        saved = self.get_saved_python_path()
        if saved:
            info = _probe_python(saved)
            if info and self._version_ok(info, min_ver, max_ver):
                return info

        for info in self.discover_pythons():
            if self._version_ok(info, min_ver, max_ver):
                return info
        # 不再放宽到 3.13+：PyTorch 等 AI 轮子常无对应 ABI（如 cp314），
        # 会导致 CUDA 安装失败后被误判为「GPU 不匹配」。更高版本由 uv 托管下载目标小版本。
        return None

    @staticmethod
    def _version_ok(
        info: PythonInfo,
        min_ver: tuple[int, int],
        max_ver: tuple[int, int],
    ) -> bool:
        if not info.is_64bit:
            return False
        v = (info.major, info.minor)
        return min_ver <= v <= max_ver

    # ── uv 发现 / 安装 ──
    def resolve_uv(self, *, force: bool = False) -> UvInfo:
        """
        解析 uv 可执行文件。
        force=True：刷新 PATH、清空 probe 缓存后重探（手动安装/拷贝后无需重启）。
        """
        if force:
            self._uv_cache = None
            _uv_probe_cache.clear()
            refresh_process_path()
        if not force and self._uv_cache and self._uv_cache.found and Path(self._uv_cache.path).is_file():
            ensure_exe_dir_on_path(self._uv_cache.path)
            return self._uv_cache

        saved = self.get_saved_uv_path()
        if saved:
            info = _probe_uv(saved, use_cache=not force)
            if info:
                info.source = "saved"
                ensure_exe_dir_on_path(info.path)
                self._uv_cache = info
                return info

        bundled = self.bundled_uv_path()
        info = _probe_uv(bundled, use_cache=not force)
        if info:
            info.source = "bundled"
            ensure_exe_dir_on_path(info.path)
            self._uv_cache = info
            return info

        which = shutil.which("uv")
        if which:
            info = _probe_uv(which, use_cache=not force)
            if info:
                info.source = "path"
                ensure_exe_dir_on_path(info.path)
                self._uv_cache = info
                return info

        # Windows：where + 常见用户目录兜底
        if sys.platform == "win32":
            try:
                r = _run(["where.exe", "uv"], timeout=5)
                if r.returncode == 0:
                    for line in (r.stdout or "").splitlines():
                        p = line.strip().strip('"')
                        if not p:
                            continue
                        info = _probe_uv(p, use_cache=not force)
                        if info:
                            info.source = "path"
                            ensure_exe_dir_on_path(info.path)
                            self._uv_cache = info
                            return info
            except Exception:
                pass

        info = UvInfo(found=False, source="not_found")
        self._uv_cache = info
        return info

    def install_uv(self, progress: ProgressCb | None = None) -> UvInfo:
        """安装到项目 runtime/uv，必须通过该位置的实际运行检查。"""
        self.invalidate_caches(uv=True)
        target = self.bundled_uv_path()
        if progress:
            progress("uv", 5, f"准备安装 uv 到 {target}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise RuntimeError(describe_error(exc, path=target.parent, action="创建 uv 目录失败")) from exc
        if sys.platform == "win32":
            return self._install_uv_windows(target.parent, target, progress)
        self._install_uv_unix(target.parent, progress)
        if not target.is_file() and (which := shutil.which("uv")):
            shutil.copy2(which, target)
        return self._verify_and_save_uv(target, progress)

    def _verify_and_save_uv(self, target: Path, progress: ProgressCb | None) -> UvInfo:
        if progress:
            progress("uv", 95, f"验证安装后的 uv --version\n{target}")
        info = _probe_uv(target, strict=True)
        if sys.platform == "win32" and info.version.split()[1] != _UV_VERSION:
            raise RuntimeError(f"安装后的 uv 版本不符，预期 {_UV_VERSION}，实际 {info.version}\n{target}")
        info.source = "bundled"
        previous = self.get_saved_uv_path()
        try:
            self.set_uv_path(info.path)
        except OSError as exc:
            self._settings["uv_path"] = previous
            path = getattr(config, "RUNTIME_SETTINGS_PATH", None) or Path(config.RUNTIME_DIR) / "runtime_settings.json"
            raise RuntimeError(describe_error(exc, path=path, action="保存 uv 路径失败")) from exc
        if progress:
            progress("uv", 100, f"{info.version} 已就绪\n{info.path}")
        return info

    def _uv_sources(self):
        # 内置国内源优先使用另一国内镜像兜底。尊重用户明确选择的官方源或自定义站。
        index = self.get_pip_index_url().rstrip("/")
        if index.endswith("/simple") and index != "https://pypi.org/simple":
            yield index.removesuffix("/simple") + _UV_WHEEL, _UV_WHEEL_CHECK
            if index in {url for _, url in PIP_INDEX_PRESETS}:
                backup = ("https://pypi.mirrors.ustc.edu.cn" if index == DEFAULT_PIP_INDEX_URL
                          else DEFAULT_PIP_INDEX_URL.removesuffix("/simple"))
                yield backup + _UV_WHEEL, _UV_WHEEL_CHECK
        yield "https://files.pythonhosted.org" + _UV_WHEEL, _UV_WHEEL_CHECK
        proxy = self.rewrite_github_url(_UV_ZIP)
        if proxy != _UV_ZIP:
            yield proxy, _UV_ZIP_CHECK
        yield _UV_ZIP, _UV_ZIP_CHECK

    def _install_uv_windows(self, dest_dir: Path, target: Path, progress: ProgressCb | None) -> UvInfo:
        import tempfile

        step = 10

        def emit(percent, message):
            nonlocal step
            step = max(step, percent)
            if progress:
                progress("uv", step, message)

        action, path = "创建 uv 临时目录失败", dest_dir
        try:
            with tempfile.TemporaryDirectory(dir=dest_dir, prefix=".uv-", ignore_cleanup_errors=True) as temp:
                archive = Path(temp) / "uv.part"
                staged = Path(temp) / "uv.exe"
                action, path = "写入 uv 安装包失败", archive
                errors = []
                for url, check in self._uv_sources():
                    try:
                        parsed = urllib.parse.urlsplit(url)
                        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
                                or parsed.query or parsed.fragment):
                            continue
                    except ValueError:
                        continue
                    host = parsed.hostname
                    emit(10, f"从 {host} 下载 uv {_UV_VERSION}（{check[0] / 1048576:.1f} MiB）")
                    try:
                        def report(count):
                            percent = 10 + int(45 * count / check[0])
                            if percent >= step + 5:
                                emit(percent, f"{host} 已下载 {count / 1048576:.1f} MiB")

                        _download_uv(url, archive, check, report)
                    except _UvDownloadError as exc:
                        errors.append(f"{host} · {safe_text(exc, limit=800)}")
                        emit(step, errors[-1])
                        continue
                    emit(60, f"{host} 的安装包已通过大小和 SHA-256 校验")
                    break
                else:
                    raise RuntimeError(f"全部下载源均失败，uv 目标路径 {target}\n" + "\n".join(errors))

                emit(68, f"提取 uv.exe 到临时目录\n{staged}")
                action, path = "解压 uv.exe 失败", staged
                _extract_uv(archive, staged)
                emit(78, f"验证临时文件 uv --version\n{staged}")
                info = _probe_uv(staged, strict=True)
                if info.version.split()[1] != _UV_VERSION:
                    raise RuntimeError(f"uv 版本不符，预期 {_UV_VERSION}，实际 {info.version}\n{staged}")
                # 独立调用或模型创建时也可能更新已有 uv。最终路径受执行策略限制时恢复旧文件。
                previous = None
                if target.is_file():
                    action, path = "备份现有 uv.exe 失败", target
                    previous = Path(temp) / "previous.exe"
                    shutil.copy2(target, previous)
                emit(88, f"写入已验证的 uv.exe\n{target}")
                action, path = "替换 uv.exe 失败，请关闭正在运行的 uv 后重试", target
                for attempt in range(3):
                    try:
                        os.replace(staged, target)
                        break
                    except PermissionError:
                        if attempt == 2:
                            raise
                        time.sleep(0.25 * (attempt + 1))
                try:
                    return self._verify_and_save_uv(target, progress)
                except Exception as exc:
                    try:
                        if previous is not None:
                            os.replace(previous, target)
                        else:
                            target.unlink(missing_ok=True)
                    except OSError as restore:
                        message = "还原 uv 安装失败"
                        if previous is not None:
                            # 最终路径突然被锁定时保留已备份的旧文件，避免随临时目录清理掉。
                            saved = previous.rename(dest_dir / (Path(temp).name + ".bak"))
                            message += f"。旧文件已保留在 {saved}"
                        raise RuntimeError(describe_error(restore, path=target, action=message)) from exc
                    raise
        except (OSError, ValueError, zipfile.BadZipFile) as exc:
            raise RuntimeError(describe_error(exc, path=path, action=action)) from exc

    def _install_uv_unix(self, dest_dir: Path, progress: ProgressCb | None):
        if progress:
            progress("uv", 20, "通过官方脚本安装 uv…")
        # UV_INSTALL_DIR 指定安装目录
        env = {"UV_INSTALL_DIR": str(dest_dir)}
        r = _run(
            ["sh", "-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"],
            timeout=300,
            env=env,
        )
        if r.returncode != 0:
            raise RuntimeError(r.stderr or r.stdout or "uv install.sh 失败")

    # ── 模型环境 ──
    def resolve_required_packages(self, model_id: str, packages: list[str] | None = None) -> list[str]:
        """优先用调用方列表；否则从模型注册表 env_check_packages / env_packages 推导。"""
        if packages:
            return _normalize_check_names(packages)
        try:
            from core.matting.model_registry import get_model_info
            meta = get_model_info(model_id)
        except Exception:
            meta = None
        if meta is None:
            return []
        if meta.env_check_packages:
            return _normalize_check_names(list(meta.env_check_packages))
        return _normalize_check_names(list(meta.env_packages))

    def model_imports(self, model_id: str, *, inference: bool = False) -> list[str]:
        """安装和诊断检查完整清单。推理只预检基础依赖，其余由各模型按需导入。"""
        names = [_import_name_for(name) for name in self.resolve_required_packages(model_id)]
        if inference:
            return [name for name in names if name in {"torch", "PIL", "numpy", "safetensors"}]
        return names

    def check_packages_in_python(
        self,
        python_exe: str | Path,
        packages: list[str],
    ) -> tuple[list[str], list[str], str]:
        """
        在指定 python 中检测依赖。
        返回 (missing, present, error_message)。
        使用 JSON 标记行，避免警告/ANSI 污染解析。
        """
        names = _normalize_check_names(packages)
        if not names:
            return [], [], ""
        mods = [_import_name_for(n) for n in names]
        # 子进程只打印一行 PF_DEPS_JSON={...}
        code = r"""
import json, sys
mods = %s
names = %s
miss, ok, errs = [], [], {}
for m, n in zip(mods, names):
    try:
        __import__(m)
        ok.append(n)
    except Exception as e:
        miss.append(n)
        errs[n] = type(e).__name__ + ': ' + str(e)[:160]
sys.stdout.write('PF_DEPS_JSON=' + json.dumps(
    {'missing': miss, 'ok': ok, 'errors': errs}, ensure_ascii=False
) + '\n')
sys.stdout.flush()
""" % (repr(mods), repr(names))
        try:
            # torch 冷启动 import 较慢；超时过短会在批处理/杀毒扫描时误报缺依赖
            r = _run([str(python_exe), "-c", code], timeout=120)
        except subprocess.TimeoutExpired:
            return [], [], "探测失败: timeout（依赖探测超时，环境未必损坏）"
        except Exception as e:
            return [], [], f"探测失败: {e}"

        stdout = _strip_ansi(r.stdout or "")
        stderr = _strip_ansi(r.stderr or "")
        payload = None
        for line in stdout.splitlines():
            line = line.strip()
            if line.startswith("PF_DEPS_JSON="):
                raw = line[len("PF_DEPS_JSON="):]
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    payload = None
                break

        if payload is None:
            # 解析失败时不要把全部包名标成 missing（会误导成「环境未配置」）
            hint = (stderr or stdout or f"exit={r.returncode}")[-500:]
            hint = _strip_ansi(hint).replace("\x1b", "")
            return [], [], f"依赖探测输出异常: {hint}"

        missing = [str(x) for x in (payload.get("missing") or []) if str(x).strip()]
        # 过滤明显不是包名的噪声
        missing = [
            m for m in missing
            if m.isidentifier() or all(c.isalnum() or c in "-_." for c in m)
        ]
        present = [str(x) for x in (payload.get("ok") or []) if str(x).strip()]
        err = ""
        if missing and payload.get("errors"):
            parts = [f"{k}: {v}" for k, v in list(payload["errors"].items())[:4]]
            err = "; ".join(parts)
        return missing, present, err

    def check_model_python(self, model_id: str, py: Path, *, force: bool = False) -> ModelEnvStatus:
        """启动推理和完整校验共享解释器检查，此处不导入任何模型库。"""
        st = ModelEnvStatus(model_id, str(self.model_env_dir(model_id)), python_path=str(py))
        info = _probe_python(py, use_cache=not force)
        if not info:
            st.detail = "环境内 Python 无法运行，请复检解释器路径或启动超时"
            st.fail_kind = "probe"
            return st
        st.python_version = info.version
        abi = _venv_abi(self.model_venv_dir(model_id))
        if abi and info.version_tuple != abi:
            st.fail_kind = "python"
            st.detail = (f"创建环境时使用 Python {abi[0]}.{abi[1]}，当前实际运行 {info.version}。"
                         "请点击创建 / 修复环境，重新关联原小版本以复用已安装的依赖。")
        elif not self._version_ok(info, self.DEFAULT_PY_MIN, self.DEFAULT_PY_MAX):
            st.fail_kind = "python"
            st.detail = (f"模型环境实际运行 Python {info.version} "
                         f"({'64' if info.is_64bit else '32'} 位)，需要 3.10–3.12（64 位）。"
                         "请检查重装系统后基础解释器的路径和版本，再创建 / 修复环境。")
        return st

    def get_model_env_status(
        self,
        model_id: str,
        required_packages: list[str] | None = None,
        *,
        quick: bool = False,
        force: bool = False,
    ) -> ModelEnvStatus:
        """
        quick=True：只判断 venv / meta（不 import），供 UI 轻量展示。
        quick=False：子进程真实 import 校验依赖（带缓存）。
        """
        env_dir = self.model_env_dir(model_id)
        pkgs = self.resolve_required_packages(model_id, required_packages)
        cache_key = f"{model_id}|{'q' if quick else 'f'}|{'+'.join(pkgs)}"
        if not force and cache_key in self._env_status_cache:
            return self._env_status_cache[cache_key]

        py = self.model_python(model_id)
        st = ModelEnvStatus(model_id=model_id, env_dir=str(env_dir))
        if py is None:
            st.detail = "尚未创建隔离环境"
            self._env_status_cache[cache_key] = st
            return st

        st.python_path = str(py)
        meta_path = env_dir / "env_meta.json"
        meta_data: dict = {}
        if meta_path.is_file():
            try:
                meta_data = json.loads(meta_path.read_text(encoding="utf-8"))
            except Exception:
                meta_data = {}

        if quick:
            st.ready = False
            st.detail = "已创建（未校验依赖）"
            st.python_version = str(meta_data.get("python_version") or "")
            st.torch_version = str(meta_data.get("torch_version") or "")
            st.torch_build = str(meta_data.get("torch_build") or "")
            st.torch_cuda_available = bool(meta_data.get("torch_cuda_available"))
            st.torch_cuda_version = str(meta_data.get("torch_cuda_version") or "")
            # quick 只信任 meta.ready==True，且缺失列表为空
            if meta_data.get("ready") is True and not meta_data.get("missing"):
                st.ready = True
                st.detail = "环境就绪（缓存）"
            elif meta_data.get("missing"):
                miss = [str(x) for x in meta_data.get("missing") or []]
                # 过滤历史脏数据（ANSI 等）
                miss = [m for m in miss if m.isidentifier() or all(c.isalnum() or c in "-_." for c in m)]
                if miss:
                    st.missing_packages = miss
                    st.detail = f"缺少: {', '.join(miss)}"
            self._env_status_cache[cache_key] = st
            return st

        st = self.check_model_python(model_id, py, force=force)
        if st.fail_kind:
            self._env_status_cache.pop(cache_key, None)
            return st

        if not pkgs:
            st.ready = True
            st.detail = "环境就绪"
            self._fill_torch_status(st, py)
            self._env_status_cache[cache_key] = st
            return st

        missing, present, err = self.check_packages_in_python(py, pkgs)
        st.missing_packages = missing
        # 瞬时探测失败（超时/输出异常）不写死 ready=False 进长期缓存，
        # 避免批处理下一张图继续吃到错误结论
        probe_transient = bool(err) and (
            "探测失败" in err or "依赖探测输出异常" in err or "timeout" in err.lower()
        )
        if not missing and not probe_transient:
            st.ready = True
            st.fail_kind = ""
            st.detail = f"环境就绪（{len(present)} 项依赖）"
            self._fill_torch_status(st, py)
            # 就绪详情附带 torch 构建，便于配置页一眼区分 CPU/CUDA
            if st.torch_version:
                build = st.torch_build or "?"
                cu = "CUDA可用" if st.torch_cuda_available else "CUDA不可用"
                st.detail = (
                    f"环境就绪（{len(present)} 项依赖）  ·  "
                    f"torch {st.torch_version} [{build}]  ·  {cu}"
                )
                if st.torch_error:
                    st.detail += f"。{st.torch_error}"
        elif not missing and probe_transient:
            st.ready = False
            st.fail_kind = "probe"
            st.detail = err
            # 不缓存瞬时失败
            return st
        else:
            st.ready = False
            kind = classify_import_errors(err or "")
            st.fail_kind = kind
            # DLL 加载失败时包往往已装上，避免只显示「缺少 xxx」造成误导
            if kind == "dll":
                vc = detect_vc_redist()
                head = "依赖已安装但无法加载（DLL/运行库问题）"
                if missing:
                    head += f"；受影响: {', '.join(missing)}"
                st.detail = head
                if err:
                    st.detail += f"  [{err[:220]}]"
                if vc.applicable and not vc.ok:
                    st.detail += f"\n{vc.detail}"
                st.detail += "\n" + format_env_failure_hint(
                    fail_kind="dll", detail=err or st.detail, missing=missing, vc=vc
                )
            else:
                st.detail = f"缺少: {', '.join(missing)}" if missing else "依赖未就绪"
                if err:
                    st.detail += f"  [{err[:200]}]"
                st.detail += "\n" + format_env_failure_hint(
                    fail_kind=kind, detail=err or st.detail, missing=missing
                )
            # 即使缺包也尽量带上已装 torch 信息
            if "torch" not in {m.lower() for m in missing}:
                self._fill_torch_status(st, py)
        self._env_status_cache[cache_key] = st
        return st

    def _fill_torch_status(self, st: ModelEnvStatus, python_exe: str | Path) -> None:
        """填充 ModelEnvStatus 的 torch 字段（失败静默）。"""
        try:
            tb = self.probe_torch_build(python_exe)
        except Exception:
            return
        st.torch_version = str(tb.get("version") or "")
        st.torch_cuda_available = bool(tb.get("cuda_available"))
        st.torch_cuda_version = str(tb.get("cuda_version") or "")
        st.torch_build = str(tb.get("build") or "")
        st.torch_error = str(tb.get("error") or "")

    def env_exists(self, model_id: str) -> bool:
        """纯路径判断，零子进程。"""
        return self.model_python(model_id) is not None

    def probe_torch_build(self, python_exe: str | Path) -> dict:
        """
        在指定解释器中探测 torch 版本与 CUDA 可用性。
        返回 dict: version / cuda_available / cuda_version / build /
                   device_capability / arch_list / gpu_arch_ok
        """
        code = r"""
import json, sys
out = {
    'version': '', 'cuda_available': False, 'cuda_version': '',
    'build': 'unknown', 'device_capability': '', 'arch_list': [],
    'gpu_arch_ok': None, 'gpu_name': '',
}
try:
    import torch
    out['version'] = str(getattr(torch, '__version__', '') or '')
    out['cuda_available'] = bool(torch.cuda.is_available())
    cv = getattr(getattr(torch, 'version', None), 'cuda', None)
    out['cuda_version'] = str(cv or '') or ''
    ver = out['version'].lower()
    if '+cu' in ver or out['cuda_version']:
        out['build'] = 'cuda'
    elif '+cpu' in ver:
        out['build'] = 'cpu'
    elif out['cuda_available']:
        out['build'] = 'cuda'
    else:
        out['build'] = 'cpu'
    if out['cuda_available']:
        try:
            out['gpu_name'] = str(torch.cuda.get_device_name(0) or '')
        except Exception:
            pass
        try:
            maj, minr = torch.cuda.get_device_capability(0)
            out['device_capability'] = f'{maj}.{minr}'
        except Exception:
            pass
        try:
            arches = list(torch.cuda.get_arch_list() or [])
            out['arch_list'] = arches
        except Exception:
            arches = []
        # NVIDIA Ada 允许用 sm_86 在 sm_89 上运行，PTX 也可能即时编译。
        # get_arch_list 只作诊断，实际执行并同步结果才能识别驱动和内核问题。
        try:
            result = (torch.ones(2, device='cuda') + 1).sum().item()
            if result != 4:
                raise RuntimeError('CUDA 计算结果异常')
            out['gpu_arch_ok'] = True
        except Exception as e:
            out['gpu_arch_ok'] = False
            out['cuda_available'] = False
            out['error'] = type(e).__name__ + ': ' + str(e)[:500]
    try:
        import torchvision
        out['torchvision'] = str(torchvision.__version__)
    except Exception as e:
        out['vision_error'] = type(e).__name__ + ': ' + str(e)[:300]
    from importlib.metadata import version, PackageNotFoundError
    try:
        out['torchaudio'] = version('torchaudio')
    except PackageNotFoundError:
        pass
except Exception as e:
    out['error'] = type(e).__name__ + ': ' + str(e)[:160]
sys.stdout.write('PF_TORCH_JSON=' + json.dumps(out, ensure_ascii=False) + '\n')
"""
        try:
            r = _run([str(python_exe), "-c", code], timeout=90)
        except Exception as e:
            return {
                "version": "",
                "cuda_available": False,
                "cuda_version": "",
                "build": "unknown",
                "error": str(e),
            }
        payload = None
        # stderr 里可能有 sm 不兼容警告，stdout 才是 JSON
        for line in _strip_ansi(r.stdout or "").splitlines():
            line = line.strip()
            if line.startswith("PF_TORCH_JSON="):
                try:
                    payload = json.loads(line[len("PF_TORCH_JSON="):])
                except json.JSONDecodeError:
                    payload = None
                break
        if not isinstance(payload, dict):
            return {
                "version": "",
                "cuda_available": False,
                "cuda_version": "",
                "build": "unknown",
                "error": "probe_failed",
            }
        return payload

    def ensure_torch(
        self, *, uv_path: str, python_exe: str, torch_pkgs: list[str],
        plan: TorchInstallPlan, cwd: Path, progress: ProgressCb | None, model_id: str,
    ) -> list[str]:
        """复用能运行的构建，否则仅安装一套。返回后续解析需保留的确切版本。"""
        names = [_package_base_name(p) for p in torch_pkgs]
        current = self.probe_torch_build(python_exe)

        def cuda_tag(info):
            return "cu" + info["cuda_version"].replace(".", "") if info.get("cuda_version") else ""

        def pins(info):
            versions = {"torch": info.get("version"), "torchvision": info.get("torchvision"),
                        "torchaudio": info.get("torchaudio")}
            return [f"{name}=={versions[name]}" for name in names if versions.get(name)]

        valid_cuda = current.get("build") == "cuda" and current.get("cuda_available")
        reusable = valid_cuda or (plan.driver_ok and plan.flavor == "cpu" and current.get("build") == "cpu")
        satisfied = all(spec in (name, pin) for name, spec, pin in zip(names, torch_pkgs, pins(current)))
        if reusable and len(pins(current)) == len(names) and satisfied:
            # 允许旧环境中通过实际算子校验的构建，包括可用于 CPU 的 CUDA 包。
            plan.cuda_tag = cuda_tag(current)
            plan.flavor = current["build"]
            plan.index_url = ""
            plan.reason = f"已验证并复用 PyTorch {current['version']}"
            plan.driver_ok = True
            plan.driver_hint = ""
            if progress:
                progress(model_id, 46, plan.reason)
            return pins(current)

        if not plan.driver_ok:
            raise RuntimeError(f"{plan.driver_hint} 暂停下载。也可选择 CPU 后重新创建。")
        if (plan.flavor == "cuda" and cuda_tag(current) == plan.cuda_tag
                and current.get("build") == "cuda" and not valid_cuda):
            raise RuntimeError(
                f"已安装 {current['version']}，但 CUDA 运算失败。"
                f"{current.get('error') or '请核对显卡驱动和 CUDA_VISIBLE_DEVICES。'}"
                "请先排查驱动或选择 CPU，未重复下载。"
            )

        # 只有已装了错误类型的包才要求替换，防止 uv 将已有 CPU 版视为满足要求。
        replace = []
        if current.get("version") and (not reusable or cuda_tag(current) != plan.cuda_tag):
            for name in names:
                replace.extend(["--reinstall-package", name])
        elif current.get("vision_error") and "torchvision" in names and "No module named" not in current["vision_error"]:
            replace.extend(["--reinstall-package", "torchvision"])
        # 在大文件安装前确定单一来源。只切换同一个算力标签下的索引。
        official = plan.index_url
        tag = plan.cuda_tag if plan.flavor == "cuda" else "cpu"
        indexes = [official]
        if official == f"{PYTORCH_WHL_BASE}/{tag}":
            indexes.insert(0, f"{sources.TORCH_MIRROR}/{tag}")
        for index in indexes:
            cmd = [
                uv_path, "pip", "install", "--python", python_exe, "--no-config",
                "--only-binary", ":all:", "--index-url", index, *replace, *torch_pkgs,
            ]
            if progress:
                progress(model_id, 32, f"预解析 PyTorch {plan.display} · {index}")
            result = _run([*cmd, "--dry-run"], timeout=None, cwd=cwd, env={"UV_HTTP_RETRIES":"1"})
            if not result.returncode:
                plan.index_url = index
                break
            if index == official or not sources.failed_source(result):
                raise RuntimeError(describe_error(_strip_ansi(result.stderr or result.stdout or ""), path=cwd,
                    action=f"PyTorch {plan.display} 预解析失败 · {index}。已停止，未切换其他版本。"))
            sources.report_retry(progress, model_id, 32, "上海交大 PyTorch 镜像", result)
        if progress:
            progress(model_id, 34, f"安装 PyTorch {plan.display} · {plan.index_url}")
        result = _run(cmd, timeout=None, cwd=cwd, env={"UV_HTTP_TIMEOUT":os.environ.get("UV_HTTP_TIMEOUT","120")})
        if result.returncode:
            raise RuntimeError(describe_error(_strip_ansi(result.stderr or result.stdout or ""), path=cwd,
                action=f"PyTorch {plan.display} 安装失败 · {plan.index_url}。保留下载缓存，未切换其他版本。"))
        actual = self.probe_torch_build(python_exe)
        valid = actual.get("build") == plan.flavor and len(pins(actual)) == len(names)
        if plan.flavor == "cuda":
            valid = valid and actual.get("cuda_available") and cuda_tag(actual) == plan.cuda_tag
        if not valid:
            error = actual.get("error") or actual.get("vision_error") or "请检查驱动、CUDA 可见设备与依赖组合"
            raise RuntimeError(
                f"PyTorch {plan.display} 验证失败，实际版本 {actual.get('version') or '无法导入'}。"
                f"{error}。已停止，未轮换下载。"
            )
        if progress:
            progress(model_id, 46, f"PyTorch {actual['version']} · {plan.display} 验证通过")
        return pins(actual)

    def write_env_meta(
        self,
        model_id: str,
        *,
        base_python: str = "",
        packages: list[str] | None = None,
        status: ModelEnvStatus | None = None,
        torch_plan: TorchInstallPlan | None = None,
    ):
        env_dir = self.model_env_dir(model_id)
        env_dir.mkdir(parents=True, exist_ok=True)
        st = status or self.get_model_env_status(model_id, force=True)
        plan = torch_plan or getattr(self, "_last_torch_plan", None)
        meta = {
            "model_id": model_id,
            "base_python": base_python,
            "python_version": st.python_version,
            "packages": packages or [],
            "check_packages": self.resolve_required_packages(model_id, packages),
            "ready": bool(st.ready),
            "missing": list(st.missing_packages),
            "detail": st.detail,
            "torch_version": st.torch_version,
            "torch_build": st.torch_build,
            "torch_cuda_available": bool(st.torch_cuda_available),
            "torch_cuda_version": st.torch_cuda_version,
        }
        if plan is not None:
            meta["torch_install"] = {
                "flavor": plan.flavor,
                "cuda_tag": plan.cuda_tag,
                "index_url": plan.index_url,
                "reason": plan.reason,
            }
        marker = env_dir / "env_meta.json"
        marker.write_text(
            json.dumps(meta, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        self.invalidate_caches(env=model_id)

    def ensure_model_env(
        self,
        model_id: str,
        *,
        python_version: str = "3.12",
        packages: list[str] | None = None,
        progress: ProgressCb | None = None,
        force_recreate: bool = False,
        device: str = "auto",
    ) -> ModelEnvStatus:
        """
        使用 uv 为模型创建隔离 venv 并安装依赖。
        packages: 传给 `uv pip install` 的规格列表。
        """
        # 若未显式传入 packages，从注册表取完整依赖列表
        if not packages:
            from core.matting.model_registry import get_model_info
            meta = get_model_info(model_id)
            if not meta or not meta.env_packages:
                raise ValueError("模型未注册或未配置依赖")
            packages = list(meta.env_packages)
        # 原始规格（写入 meta / 校验映射）；安装规格可经 GitHub 代理改写
        packages_orig = list(packages or [])
        packages = self.rewrite_git_package_specs(packages_orig)
        required_check = self.resolve_required_packages(model_id, packages_orig)
        need_git = packages_need_git(packages_orig)
        git_env = self.git_proxy_env() if need_git else {}

        with self._busy_lock:
            if self._busy:
                raise RuntimeError("已有环境任务在进行中，请稍候")
            self._busy = True

        self._last_torch_plan = None
        try:
            # 创建环境前刷新 PATH：用户可能刚装 Git/uv 且只点了「重新检测」
            refresh_process_path()

            if progress:
                progress(model_id, 2, "检查 uv…")
            # force：拾取手动拷贝到 runtime/uv 或 PATH 新装的 uv，并清 probe 缓存
            uv = self.resolve_uv(force=True)
            if not uv.found:
                if progress:
                    progress(model_id, 5, "未找到 uv，开始自动安装…")
                uv = self.install_uv(progress=progress)
            if uv.found and uv.path:
                ensure_exe_dir_on_path(uv.path)

            # git+https 依赖（如 BEN2）需要本机 git
            if need_git:
                if progress:
                    progress(model_id, 8, "检查 Git…")
                git = self.resolve_git(force=True)
                if not git.found:
                    raise RuntimeError(
                        "未检测到 Git 客户端。\n"
                        "BEN2 等模型需通过 git+https 拉取代码包，请先安装 Git。\n"
                        "安装后无需重启：到「开发环境」点「重新检测 Git」，"
                        "确认状态为已就绪后再创建环境。\n"
                        f"下载: {GIT_DOWNLOAD_URL}"
                    )
                # 再次确保 git 在 PATH（uv 子进程继承）
                if git.path:
                    ensure_exe_dir_on_path(git.path)
                # 安装 git 依赖时把当前 PATH 并入代理 env，避免 only insteadOf 丢 PATH
                if git_env is not None:
                    git_env = {
                        **git_env,
                        "PATH": os.environ.get("PATH", ""),
                    }
                gh_proxy = self.get_github_proxy()
                if progress:
                    git_label = git.version or git.path or "ok"
                    if gh_proxy:
                        progress(
                            model_id, 9,
                            f"Git 已就绪（{git_label}）· GitHub 代理: {gh_proxy}",
                        )
                    else:
                        progress(
                            model_id, 9,
                            f"Git 已就绪（{git_label}）· 直连 GitHub（可在开发环境配置代理）",
                        )

            # 只使用经过本项目验证的 Python 版本。
            target_py = (python_version or "3.12").strip() or "3.12"
            parts = target_py.split(".")
            try:
                target_major = int(parts[0])
                target_minor = int(parts[1]) if len(parts) > 1 else 12
            except ValueError:
                target_major, target_minor = 3, 12
                target_py = "3.12"
            if (target_major, target_minor) < (3, 10) or (target_major, target_minor) > (3, 12):
                if progress:
                    progress(
                        model_id, 12,
                        f"目标 Python {target_py} 超出支持范围，改用 3.12",
                    )
                target_py = "3.12"
                target_major, target_minor = 3, 12

            if progress:
                progress(model_id, 12, f"解析基础 Python（目标 {target_py}）…")
            # 仅接受目标小版本；找不到本机解释器时仍可用 uv 按版本号托管下载
            base = self.resolve_base_python(
                min_ver=(target_major, target_minor),
                max_ver=(target_major, target_minor),
            )
            if base is None:
                # 同主版本内可接受的兜底：3.10–3.12 中任意已安装版本（仍不接受 3.13+）
                base = self.resolve_base_python(
                    min_ver=(3, 10),
                    max_ver=(3, 12),
                )
            if base is not None and not self.get_saved_python_path():
                self.set_python_path(base.path)

            env_dir = self.model_env_dir(model_id)
            venv_dir = self.model_venv_dir(model_id)
            env_dir.mkdir(parents=True, exist_ok=True)

            need_recreate = bool(force_recreate)
            if venv_dir.exists() and not need_recreate:
                existing_py = self.model_python(model_id)
                info = _probe_python(existing_py, use_cache=False) if existing_py else None
                abi = _venv_abi(venv_dir)
                if abi and self.DEFAULT_PY_MIN <= abi <= self.DEFAULT_PY_MAX and (
                    not info or not info.is_64bit or info.version_tuple != abi
                ):
                    # 路径失效或同一路径的解释器被升级。仅恢复原 ABI，不清空已有大包。
                    base = self.resolve_base_python(min_ver=abi, max_ver=abi)
                    version = f"{abi[0]}.{abi[1]}"
                    if progress:
                        progress(model_id, 16, f"重新关联 Python {version}，保留已有模型依赖…")
                    result = sources.create_venv(
                        _run, [uv.path, "venv", "--allow-existing", "--python",
                         base.path if base else version, str(venv_dir)],
                        timeout=300, cwd=env_dir, progress=progress, model=model_id, percent=16,
                    )
                    restored = self.model_python(model_id)
                    info = _probe_python(restored, use_cache=False) if restored else None
                    if result.returncode or not info or not self._version_ok(info, abi, abi):
                        detail = _strip_ansi(result.stderr or result.stdout or "解释器未通过版本检查")
                        raise RuntimeError(describe_error(detail, path=venv_dir,
                            action=f"无法重新关联原 Python {version}。请检查解释器和 uv。"))
                elif not info or not self._version_ok(info, self.DEFAULT_PY_MIN, self.DEFAULT_PY_MAX):
                    need_recreate = True

            if need_recreate and venv_dir.exists():
                if progress:
                    progress(model_id, 15, "删除旧环境…")
                # 常驻抠图 worker 可能仍持有旧 venv 的 python.exe/DLL，先尽量关闭
                try:
                    from core.matting.inference import shutdown_matting_workers
                    shutdown_matting_workers()
                except Exception:
                    pass
                _rmtree_retry(venv_dir)

            if not self.model_python(model_id):
                # 优先按版本号创建：uv 可自动下载托管 CPython，避免误用本机 3.13/3.14
                # 本机已有精确匹配时再用其路径（更快、离线友好）
                create_attempts: list[tuple[str, str]] = []
                if base is not None and (base.major, base.minor) == (target_major, target_minor):
                    create_attempts.append((base.path, f"本机 {base.version}"))
                create_attempts.append((target_py, f"uv 托管 {target_py}"))
                if base is not None and (base.major, base.minor) != (target_major, target_minor):
                    # 仅当目标版本托管失败时，才退到本机 3.10–3.12 其它小版本
                    create_attempts.append(
                        (base.path, f"本机兜底 {base.version}")
                    )

                last_err = ""
                created = False
                for py_spec, label in create_attempts:
                    if progress:
                        progress(model_id, 20, f"创建虚拟环境（{label}）…")
                    # 托管下载可能较慢
                    timeout = 300 if py_spec == target_py else 180
                    r = sources.create_venv(
                        # --clear：残留/损坏的 .venv 目录直接替换，避免
                        # "A directory already exists" 报错卡死重建流程
                        _run, [uv.path, "venv", "--clear", "--python", py_spec, str(venv_dir)],
                        timeout=timeout, cwd=env_dir, progress=progress, model=model_id,
                    )
                    if r.returncode == 0 and self.model_python(model_id):
                        created = True
                        break
                    last_err = _strip_ansi(r.stderr or r.stdout or "")
                    if sources.local_failure(last_err):
                        raise RuntimeError(describe_error(last_err, path=venv_dir, action="创建隔离环境失败"))
                    # 失败残留目录清理后再试下一种
                    if venv_dir.exists():
                        _rmtree_retry(venv_dir)

                if not created:
                    hint = (
                        f"无法创建 Python {target_py} 虚拟环境。\n"
                        "请确认：\n"
                        "1. 已安装 uv，且网络可访问 Python 构建源（uv 可自动下载）；或\n"
                        "2. 本机已安装 64 位 Python 3.10–3.12，并在「开发环境」中选中。\n"
                        "https://www.python.org/downloads/\n"
                        "本项目的模型环境使用 64 位 Python 3.10–3.12。"
                    )
                    raise RuntimeError(describe_error(last_err or "未找到新环境的解释器",
                                                      path=venv_dir, action=hint))

            py = self.model_python(model_id)
            if py is None:
                raise RuntimeError("venv 创建后未找到 python 可执行文件")

            # 校验 venv 实际 Python 版本（双重保险）
            venv_info = _probe_python(py, use_cache=False)
            if venv_info is None or not venv_info.executable_ok:
                raise RuntimeError(f"无法探测 venv Python: {py}")
            if not self._version_ok(venv_info, self.DEFAULT_PY_MIN, self.DEFAULT_PY_MAX):
                raise RuntimeError(
                    f"模型环境 Python 为 {venv_info.version}，需要 3.10–3.12（64 位）。\n"
                    f"PyTorch 等依赖需要匹配的 ABI（如 cp312），"
                    f"请使用「强制重建」指定 Python {target_py}。\n"
                    f"环境目录: {venv_dir}"
                )
            if progress:
                progress(
                    model_id, 22,
                    f"venv Python: {venv_info.version}  ·  {py}",
                )

            pinned: list[str] = []
            if packages:
                torch_pkgs, non_torch = split_torch_packages(packages)
                if torch_pkgs:
                    if sys.platform == "win32":
                        vc = detect_vc_redist(force=True)
                        if vc.applicable and not vc.ok:
                            raise RuntimeError(f"{vc.detail}。{vc.fix_hint}")
                        if vc.level == "warn" and progress:
                            progress(model_id, 24, f"提示: {vc.detail}")
                    plan = plan_torch_install(force_detect=True, device=device)
                    if progress:
                        progress(model_id, 30, f"PyTorch 方案: {plan.display} · {plan.reason}")
                    pinned = self.ensure_torch(
                        uv_path=uv.path, python_exe=str(py), torch_pkgs=torch_pkgs,
                        plan=plan, cwd=env_dir, progress=progress, model_id=model_id,
                    )
                    self._last_torch_plan = plan

                # 一次解析全部模型依赖，保留已通过校验的构建，避免 timm 等带来二次升级。
                if non_torch:
                    if progress:
                        progress(model_id, 52, f"安装其余 {len(non_torch)} 项模型依赖…")
                    fallbacks = []
                    if need_git and packages != packages_orig:
                        # 已保存旧版内置加速站时优先沿用，连接失败才尝试新站。
                        proxy = self.get_github_proxy()
                        direct = [*pinned, *split_torch_packages(packages_orig)[1]]
                        if proxy in ("https://ghfast.top/", "https://mirror.ghproxy.com/"):
                            fallbacks.append(("ghproxy.net", rewrite_git_package_specs(direct, DEFAULT_GITHUB_PROXY),
                                              github_proxy_env(DEFAULT_GITHUB_PROXY)))
                        if fallbacks or proxy == DEFAULT_GITHUB_PROXY:
                            fallbacks.append(("GitHub 原站", direct, {}))
                    r = sources.install_dependencies(
                        _run, [uv.path, "pip", "install", "--python", str(py)],
                        cwd=env_dir, index_args=self.pip_index_args(), packages=[*pinned, *non_torch],
                        model=model_id, progress=progress, git_env=git_env, git_fallbacks=fallbacks,
                    )
                    if r.returncode != 0:
                        err = _strip_ansi(r.stderr or r.stdout or "")
                        hint = "请检查网络、依赖镜像和 GitHub 代理。" if sources.source_failure(err) else ""
                        raise RuntimeError(describe_error(err, path=env_dir, action="依赖安装失败。"+hint))

            if progress:
                progress(model_id, 88, "校验依赖是否可导入…")
            self.invalidate_caches(env=model_id)
            st = self.get_model_env_status(
                model_id, required_check or None, force=True
            )

            # 导入失败常由 Python / DLL / 依赖冲突引起，不能据此向普通镜像再次请求 torch。
            if st.ready and self._last_torch_plan and self._last_torch_plan.flavor == "cuda":
                if not st.torch_cuda_available:
                    raise RuntimeError(f"模型依赖安装后 CUDA 验证未通过。{st.detail}")

            self.write_env_meta(
                model_id,
                base_python=base.path if base else "",
                packages=packages_orig,
                status=st,
                torch_plan=getattr(self, "_last_torch_plan", None),
            )
            # 刷新 quick 缓存
            self._env_status_cache[f"{model_id}|q|"] = ModelEnvStatus(
                model_id=model_id,
                env_dir=str(env_dir),
                python_path=st.python_path,
                ready=st.ready,
                python_version=st.python_version,
                missing_packages=list(st.missing_packages),
                detail=st.detail,
            )
            if not st.ready:
                hint = format_env_failure_hint(
                    fail_kind=st.fail_kind,
                    detail=st.detail,
                    missing=list(st.missing_packages),
                )
                # st.detail 内可能已含 hint；避免完全重复时只保留一次
                body = (st.detail or "").strip()
                if hint and hint not in body:
                    body = f"{body}\n{hint}" if body else hint
                raise RuntimeError(
                    f"环境创建完成但依赖未就绪:\n{body}"
                )
            if progress:
                progress(model_id, 100, st.detail)
            return st
        finally:
            self._busy = False

    def ensure_model_env_async(
        self,
        model_id: str,
        *,
        python_version: str = "3.12",
        packages: list[str] | None = None,
        progress: ProgressCb | None = None,
        finished: Callable[[bool, str, ModelEnvStatus | None], None] | None = None,
        force_recreate: bool = False,
    ):
        def _run_job():
            ok, msg, st = False, "", None
            try:
                st = self.ensure_model_env(
                    model_id,
                    python_version=python_version,
                    packages=packages,
                    progress=progress,
                    force_recreate=force_recreate,
                )
                ok = st.ready
                msg = st.detail
            except Exception as e:
                ok = False
                msg = str(e)
            if finished:
                finished(ok, msg, st)

        t = threading.Thread(target=_run_job, name=f"env-{model_id}", daemon=True)
        t.start()

    def run_in_model_env(
        self,
        model_id: str,
        args: list[str],
        *,
        timeout: int | None = None,
        cwd: str | Path | None = None,
    ) -> subprocess.CompletedProcess:
        """在模型隔离环境中执行: python <args...>"""
        py = self.model_python(model_id)
        if py is None:
            raise RuntimeError(
                f"模型 {model_id} 的隔离环境未就绪，请先到「配置 → 抠图模型配置」创建环境"
            )
        return _run([str(py), *args], timeout=timeout, cwd=cwd)

    def diagnose_text(self) -> str:
        """生成开发环境诊断文本"""
        lines = []
        lines.append("=== PixelFlow 开发 / AI 运行时 ===")
        lines.append(f"运行时目录: {self.runtime_root()}")
        lines.append(f"模型环境目录: {self.envs_root()}")
        lines.append("")

        lines.append("— uv —")
        uv = self.resolve_uv()
        lines.append(uv.display if uv.found else "✗ 未检测到 uv")
        if not uv.found:
            lines.append(f"  目标目录: {self.bundled_uv_path().parent}")
            lines.append(
                "  可点「安装 / 修复 uv」，或手动放置 uv.exe 后点「重新检测 uv」"
                "（刷新 PATH，无需重启）。"
            )
        lines.append("")

        lines.append("— 系统 Python（可用于创建隔离环境）—")
        pys = self.discover_pythons()
        if not pys:
            lines.append("未检测到。请安装 Python 3.10–3.12（64 位）并勾选加入 PATH。")
        else:
            for i, p in enumerate(pys, 1):
                mark = ""
                if self._version_ok(p, self.DEFAULT_PY_MIN, self.DEFAULT_PY_MAX):
                    mark = " [推荐]"
                lines.append(f"{i}. {p.display}{mark}")
        saved = self.get_saved_python_path()
        if saved:
            lines.append(f"已保存选择: {saved}")
        lines.append("")

        lines.append("— Windows VC++ 运行库（PyTorch / 原生扩展）—")
        if sys.platform == "win32":
            vc = detect_vc_redist()
            mark = {"ok": "✓", "warn": "!", "bad": "✗"}.get(vc.level, "·")
            lines.append(f"{mark} {vc.display}")
            if vc.msvcp140_version:
                lines.append(f"  System32/msvcp140.dll = {vc.msvcp140_version}")
            if vc.vcruntime140_version:
                lines.append(f"  System32/vcruntime140.dll = {vc.vcruntime140_version}")
            if vc.registry_version:
                lines.append(f"  注册表 VC++ x64 = {vc.registry_version}")
            if not vc.ok or vc.level == "warn":
                lines.append(
                    "  说明: 若 msvcp140 仍为 14.00.x（VS2015 旧文件）而注册表已是 14.4x/14.5x，"
                    "属于运行库损坏/被旧版覆盖；import torch 会报 WinError 1114 / c10.dll。"
                )
                lines.append(f"  修复下载(x64): {VC_REDIST_X64_URL}")
                lines.append(f"  官方说明: {VC_REDIST_HELP_URL}")
                lines.append("  安装或「修复」后请重启电脑，再创建/修复模型环境。")
        else:
            lines.append("非 Windows，跳过")
        lines.append("")

        lines.append("— 依赖安装镜像（仅本应用 uv pip install -i）—")
        idx = self.get_pip_index_url()
        if idx:
            lines.append(idx)
        else:
            lines.append("（未指定，使用 uv/pip 默认源）")
        lines.append(f"默认推荐: {DEFAULT_PIP_INDEX_URL}")
        lines.append("")

        lines.append("— Git（git+https 依赖 / BEN2 等）—")
        git = self.resolve_git()
        if git.found:
            lines.append(f"✓ {git.display}")
        else:
            lines.append("✗ 未检测到 Git 客户端")
            lines.append(f"  下载安装: {GIT_DOWNLOAD_URL}")
            lines.append(
                "  安装时建议勾选加入 PATH；装完后点「重新检测 Git」即可"
                "（会刷新系统 PATH，一般无需重启软件）。"
            )
        gh = self.get_github_proxy()
        if gh:
            lines.append(f"GitHub 代理: {gh}")
            sample = "git+https://github.com/yincangshiwei/BEN2.git"
            lines.append(f"改写示例: {rewrite_github_url(sample, gh)}")
        else:
            lines.append("GitHub 代理: （未启用，直连 github.com）")
            lines.append(
                "  国内网络访问 GitHub 不稳定时，可在开发环境选择 ghproxy.net 等加速站。"
            )
        lines.append("说明: 代理仅影响本应用安装过程，不修改系统 git 全局配置。")
        lines.append("")

        lines.append("— NVIDIA / PyTorch 安装策略（主流系列清单）—")
        nv = detect_nvidia_gpu()
        plan = plan_torch_install()
        matched = plan.match
        lines.append(f"GPU 检测: {nv.display}")
        if matched is not None:
            lines.append(f"系列匹配: {matched.series_name}  [{matched.match_method}]")
            if matched.summary:
                lines.append(f"摘要: {matched.summary}")
            if matched.blocked_by_driver:
                lines.append(
                    "驱动不足暂不可用: " + ", ".join(matched.blocked_by_driver)
                )
            if matched.driver_hint:
                lines.append(f"驱动提示: {matched.driver_hint}")
                lines.append(f"驱动下载: {NVIDIA_DRIVER_URL}")
        lines.append(f"自动模式新建建议: {plan.display}")
        lines.append(f"原因: {plan.reason}")
        if plan.flavor == "cuda" and plan.index_url:
            lines.append(f"CUDA 轮子索引: {plan.index_url}")
            lines.append(
                "说明: CUDA 版 torch 自带运行时，一般无需本机另装 CUDA Toolkit；"
                "一份 CUDA 版即可，配置里仍可强制用 CPU。"
                "只安装一个构建，修复时优先复用可运行版本。"
            )
        elif plan.driver_ok:
            lines.append(
                "说明: 无可用 NVIDIA 时安装 CPU 版；"
                "有独显却仍装 CPU 版时请检查驱动 / nvidia-smi 是否在 PATH。"
            )
        lines.append("")
        lines.append("清单详见 core/runtime/gpu_catalog.py；配置页「AI 帮装」可复制完整指令。")
        lines.append("")

        lines.append("— 当前应用进程 —")
        lines.append(f"sys.executable: {sys.executable}")
        lines.append(f"frozen: {getattr(sys, 'frozen', False)}")
        lines.append(f"sys.version: {sys.version.split()[0]}")
        lines.append("")

        lines.append(
            "说明: AI 抠图不在主程序进程内加载 torch，"
            "而是为每个模型维护独立 uv 环境，通过子进程调用 worker 脚本，"
            "这样打包 exe 体积不受影响，且不同模型依赖互不冲突。"
            "安装依赖时使用上方镜像 -i，不会修改系统 pip/uv 全局配置。"
            "git+https（如 BEN2）需要本机 Git；GitHub 代理将地址改写为镜像前缀，"
            "同样不改用户全局 gitconfig。"
            "PyTorch 优先上海交大镜像，预解析源不可用时回退到相同标签的官方索引。"
            "Windows 上 torch 还依赖系统 VC++ 运行库，与 pip 是否成功无关。"
        )
        return "\n".join(lines)


_mgr: RuntimeManager | None = None


def get_runtime_manager() -> RuntimeManager:
    global _mgr
    if _mgr is None:
        _mgr = RuntimeManager()
    return _mgr
