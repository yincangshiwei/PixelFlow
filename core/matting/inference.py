"""
抠图推理封装 —— 通过「每模型独立 uv 环境 + 子进程 worker」执行。

主程序（含 PyInstaller 打包）不 import torch/ben2，避免体积膨胀与依赖冲突。

批量场景默认使用常驻 worker：模型只加载一次，stdin/stdout JSON 逐张推理。
单次失败可回退到一次性子进程，保证兼容性。

性能（阶段1）：
- BEN2 内部固定 1024×1024 推理；业务侧预缩放至 1024×1024 再送 worker
- 默认只回传单通道 mask，主进程放大后贴回原图像素（RGB 不经 AI 重编码）
- 开启边缘精炼时仍走全尺寸 RGBA（精炼会改边缘前景色，需原图分辨率）

性能（阶段2）：
- GPU 真 tensor micro-batch（infer_batch），按显存自适应 batch=1~3
- CPU / refine 强制 batch=1；OOM 逐级缩小并记住本会话上限
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from core.diagnostics import model_failure, stderr_lines
from core.matting.trace import ModelTrace, enabled as tracing_enabled, matting_stop
from core.matting.model_manager import get_matting_manager
from core.matting.model_registry import get_model_info
from core.matting.workers.pixelflow_device import CudaProbeError, error_looks_oom as _error_looks_oom
from core.runtime.env_manager import get_runtime_manager
from core.runtime.process_tree import managed_tree


class MattingError(RuntimeError):
    """抠图相关错误"""

    def __init__(self, message: str = "", *, oom: bool = False):
        super().__init__(message)
        self.oom = bool(oom)


class MattingTimeout(MattingError):
    """模型进程未在规定时间内应答。"""


@dataclass
class MattingGuide:
    """逐图证据和 BEN3 评分结果。L 图中 0 为背景，255 为前景，128 不参与评分。"""

    mask: Image.Image
    chosen: int | None = None
    native: int | None = None

    def save(self, input_path: Path) -> Path:
        if self.mask.mode != "L":
            raise MattingError("BEN3 引导图必须是单通道 L 图")
        path = input_path.with_suffix(".guide.png")
        self.mask.save(path, format="PNG")
        return path

    def record(self, result: dict) -> None:
        chosen, native = result.get("chosen"), result.get("native")
        if any(type(i) is not int or i not in (0, 1, 2) for i in (chosen, native)):
            raise MattingError("BEN3 未返回有效的候选蒙版编号")
        self.chosen, self.native = chosen, native


# 本进程内已通过环境校验的模型及 CUDA 算子错误，避免每张图重复探测。
_verified_model_envs: dict[str, str] = {}
_verified_lock = threading.Lock()

# 常驻 worker 会话：key -> _PersistentMattingWorker
_sessions: dict[str, "_PersistentMattingWorker"] = {}
_sessions_lock = threading.Lock()

# 本进程内各模型会话的 batch 上限（OOM 后下调，跨文件复用）
_batch_caps: dict[str, int] = {}
_batch_caps_lock = threading.Lock()

# 常驻进程加载模型的最长时间（首次启动）
_SERVE_READY_TIMEOUT = 300
# 单张推理默认超时
_INFER_TIMEOUT = 600
# 慢速 CPU 的 BEN3 单图只在完成已知计算步骤后续时，单次等待仍有硬上限。
_BEN3_CPU_LIMIT = 1800
_BEN3_PROGRESS = ("ben3_decoder", "ben3_fusion", "ben3_fusion_high", "ben3_mask",
                  "ben3_upsample", "ben3_candidates", "write_mask")
# batch 超时按张数线性放宽（上限）
_INFER_BATCH_TIMEOUT_PER_ITEM = 600

# BEN2 推理固定边长；业务侧缩略图不超过此值即可与模型内部等价
_INFER_MAX_SIDE = 1024
# 消费级 GPU 建议上限（注册表 notes 亦写 batch≤3）
_MAX_BATCH = 3


def _workers_dir() -> Path:
    return Path(__file__).resolve().parent / "workers"


def _validate_hypothesis(model_id: str, hypothesis: int | None) -> None:
    if hypothesis is None:
        return
    if model_id != "ben3":
        raise MattingError("仅 BEN3 支持选择候选蒙版")
    if type(hypothesis) is not int or hypothesis not in (0, 1, 2):
        raise MattingError("BEN3 候选蒙版编号必须是 0、1 或 2")


def _resolve_worker_script(model_id: str) -> Path:
    meta = get_model_info(model_id)
    if meta is None or not meta.worker_script:
        raise MattingError(f"模型 {model_id} 未配置 worker 脚本")
    script = _workers_dir() / meta.worker_script
    if not script.is_file():
        raise MattingError(f"找不到 worker 脚本: {script}")
    return script


def resolve_device(preference: str | None = None) -> str:
    """返回传给 worker 的 device 参数（auto/cpu/cuda），不在主进程探测 torch"""
    mgr = get_matting_manager()
    pref = preference or mgr.get_device_preference() or "auto"
    if pref in ("auto", "cuda", "cpu"):
        return pref
    return "auto"


def clear_model_cache():
    """显式清理时重置环境校验和 OOM 记录，关闭全部常驻 worker。"""
    with _verified_lock:
        _verified_model_envs.clear()
    with _batch_caps_lock:
        _batch_caps.clear()
    shutdown_matting_workers()


def shutdown_matting_workers(*, keep_model: str | None = None):
    """关闭常驻抠图子进程，可保留当前模型。切换模型时仍记住 OOM 上限。"""
    with _sessions_lock:
        keys = [key for key, worker in _sessions.items()
                if keep_model is None or worker.model_id != keep_model]
        workers = [_sessions.pop(key) for key in keys]
    for w in workers:
        try:
            w.close()
        except Exception:
            pass


def resident_matting_model() -> tuple[dict | None, float]:
    """只读真实会话状态，避免监控触发启动或刷新空闲计时。"""
    with _sessions_lock:
        for worker in _sessions.values():
            if worker.last_used and worker.alive:
                return {"model": worker.model_id, "device": worker._actual_device}, worker.last_used
    return None, 0.0


def _probe_error_is_transient(detail: str) -> bool:
    """依赖探测超时/输出异常等瞬时失败，不应在批处理中途误判为环境损坏。"""
    d = (detail or "").lower()
    keys = (
        "探测失败",
        "timeout",
        "timed out",
        "依赖探测输出异常",
        "memory",
        "access is denied",
        "拒绝访问",
        "winerror",
    )
    return _error_looks_oom(d) or any(k in d for k in keys)


def _ensure_model_env_ready(model_id: str) -> Path:
    """已校验的环境只预检解释器，依赖与设备在真正加载模型的进程中检查。"""
    rt = get_runtime_manager()
    py = rt.model_python(model_id)
    if py is None:
        with _verified_lock:
            _verified_model_envs.pop(model_id, None)
        raise MattingError(
            f"模型 {model_id} 的隔离环境未创建。\n"
            "请打开「配置 → 抠图模型配置」点击「创建/修复环境」。"
        )

    with _verified_lock:
        if model_id in _verified_model_envs:
            return py

    quick = rt.get_model_env_status(model_id, quick=True)
    if quick.ready:
        status = rt.check_model_python(model_id, py)
        if status.fail_kind == "probe":
            status = rt.check_model_python(model_id, py, force=True)
        if status.fail_kind:
            raise MattingError(status.detail)
        # 尚未导入依赖，必须等进程报告成功才能写入 _verified_model_envs。
        return py

    # 旧环境没有就绪记录，仍走完整诊断。
    st = rt.get_model_env_status(model_id, force=False)
    if not st.ready:
        st = rt.get_model_env_status(model_id, force=True)

    if st.ready:
        with _verified_lock:
            _verified_model_envs[model_id] = st.torch_error if st.torch_build == "cuda" else ""
        return py

    # 探测瞬时失败，但 env_meta / 路径表明环境曾就绪 → 放行，由 worker 给出真实错误
    if _probe_error_is_transient(st.detail) and rt.env_exists(model_id) and not quick.missing_packages:
        return py

    miss = ", ".join(st.missing_packages) if st.missing_packages else st.detail
    raise MattingError(
        f"模型 {model_id} 环境未就绪，缺少依赖: {miss}\n"
        "请到「配置 → 抠图模型配置」点击「创建/修复环境」安装完整依赖后再试。"
    )


def _worker_device(model_id: str, device: str) -> str:
    """驱动能枚举显卡，仍可能无法运行当前构建的内核。"""
    with _verified_lock:
        error = _verified_model_envs.get(model_id)
    if not error:
        return device
    if device == "cuda":
        raise MattingError(f"CUDA 运算验证失败 ({model_id})：{error}")
    return "cpu"


def _launch_on_device(model_id: str, device: str, launch):
    """只在自动模式且 CUDA 验证明确失败时重启一次，隔离已出错的 CUDA 上下文。"""
    selected = _worker_device(model_id, device)
    try:
        return launch(selected)
    except CudaProbeError as exc:
        if selected != "auto":
            raise MattingError(f"抠图失败 ({model_id}): {exc}") from exc
        # BEN2 还会自行查询显卡选择输入精度，需在导入 torch 前隐藏故障设备。
        return launch("cpu")


def _creationflags() -> int:
    if sys.platform == "win32":
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return 0


def _worker_env(model_id: str, device: str) -> dict:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env.setdefault("PYTHONWARNINGS", "ignore")
    env.setdefault("NO_COLOR", "1")
    env["PYTHONNOUSERSITE"] = "1"
    env.pop("PF_MATTING_TRACE", None)
    if device == "cpu":
        env["CUDA_VISIBLE_DEVICES"] = "-1"
    with _verified_lock:
        verified = model_id in _verified_model_envs
    env["PF_MATTING_IMPORTS"] = "" if verified else ",".join(
        get_runtime_manager().model_imports(model_id, inference=True))
    return env


def _is_import_failure(detail: str) -> bool:
    lower = detail.lower()
    return any(key in lower for key in ("modulenotfounderror", "no module named", "importerror", "dll load failed"))


def _diagnose_worker_failure(model_id: str, detail: str) -> str:
    if not _is_import_failure(detail):
        return detail
    with _verified_lock:
        _verified_model_envs.pop(model_id, None)
    try:
        rt = get_runtime_manager()
        rt.invalidate_caches(env=model_id)
        status = rt.get_model_env_status(model_id, force=True)
        if not status.ready and status.detail:
            return f"{detail}\n{status.detail}"
    except Exception:
        # 诊断不可用时仍保留进程返回的原始错误。
        pass
    return detail


def _session_key(
    model_id: str,
    device: str,
    weights_dir: str | None,
    weights_file: str | None,
) -> str:
    return "|".join(
        [
            model_id,
            device or "auto",
            weights_dir or "",
            weights_file or "",
        ]
    )


def _batch_cap_key(model_id: str, device: str, weights_dir: str | None, weights_file: str | None) -> str:
    return _session_key(model_id, device, weights_dir, weights_file)


def get_batch_cap(
    model_id: str,
    *,
    device: str = "auto",
    weights_dir: str | None = None,
    weights_file: str | None = None,
) -> int | None:
    """返回本会话因 OOM 记下的 batch 上限；无记录则 None。"""
    key = _batch_cap_key(model_id, device, weights_dir, weights_file)
    with _batch_caps_lock:
        return _batch_caps.get(key)


def _set_batch_cap(
    model_id: str,
    cap: int,
    *,
    device: str,
    weights_dir: str | None,
    weights_file: str | None,
) -> None:
    key = _batch_cap_key(model_id, device, weights_dir, weights_file)
    cap = max(1, min(int(cap), _MAX_BATCH))
    with _batch_caps_lock:
        old = _batch_caps.get(key)
        if old is None or cap < old:
            _batch_caps[key] = cap


def recommend_matting_batch_size(
    model_id: str | None = None,
    *,
    device: str | None = None,
    refine: bool = False,
    vram_gb: float | None = None,
    actual_device: str | None = None,
) -> int:
    """
    根据设备/显存/是否 refine 给出建议 micro-batch。
    CPU 与 refine 恒为 1；GPU 按 VRAM 1~3，并受本会话 OOM 上限约束。
    """
    if refine:
        return 1

    mgr = get_matting_manager()
    mid = model_id or mgr.get_default_model_id()
    dev_pref = resolve_device(device)
    weight_file = mgr.resolve_weight_file(mid)
    model_dir = mgr.resolve_model_dir(mid)
    wdir = str(model_dir) if model_dir else None
    wfile = str(weight_file) if weight_file else None

    if (actual_device or dev_pref).lower() == "cpu":
        return 1
    with _sessions_lock:
        session = _sessions.get(_session_key(mid, dev_pref, wdir, wfile))
    if session and session.alive:
        return session.batch_limit()
    # 尚无进程时的离线估算，不以未知设备或未知显存开启并行。
    if (actual_device or dev_pref).lower() != "cuda" or not vram_gb:
        return 1
    two, three = (6, 10) if mid == "rmbg2" else (4, 8)
    base = 1 + int(vram_gb >= two) + int(vram_gb >= three)
    cap = get_batch_cap(mid, device=dev_pref, weights_dir=wdir, weights_file=wfile)
    if cap is not None:
        base = min(base, cap)
    return max(1, min(base, _MAX_BATCH))


def _weight_stamp(weights_file: str | None) -> tuple[int, int, int, int] | None:
    if not weights_file:
        return None
    info = Path(weights_file).stat()
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class _WorkerDeadline:
    """同一请求的所有协议行共用截止时间。只有模型前进到下个计算阶段才能延长。"""

    def __init__(self, timeout: float, *, cpu_progress: bool = False):
        self.started = time.monotonic()
        self.timeout = timeout
        self.end = self.started + timeout
        self.cpu_progress = cpu_progress
        self.remaining_steps = _BEN3_PROGRESS if cpu_progress else ()
        self.stop = matting_stop() if cpu_progress else None

    def advance(self, phase):
        now = time.monotonic()
        if phase not in self.remaining_steps or now >= self.end:
            return
        self.remaining_steps = self.remaining_steps[self.remaining_steps.index(phase) + 1:]
        self.end = min(now + self.timeout, self.started + _BEN3_CPU_LIMIT)

    def wait_seconds(self):
        if self.stop is not None and self.stop.is_set():
            raise InterruptedError("抠图已取消")
        left = self.end - time.monotonic()
        if left <= 0:
            limit = round(self.end - self.started, 3)
            message = f"抠图超时（>{limit:g}s）"
            if self.cpu_progress:
                message += (" · BEN3 已达到 CPU 单张推理时限" if limit >= _BEN3_CPU_LIMIT
                            else " · BEN3 长时间未进入下一计算阶段，请检查 CPU 占用")
            raise MattingTimeout(message)
        return min(left, 1.0) if self.stop is not None else left


class _PersistentMattingWorker:
    """
    常驻抠图子进程：启动时加载一次模型，之后用 stdin JSON 逐张/批量推理。
    """

    def __init__(
        self,
        model_id: str,
        *,
        device: str,
        weights_dir: str | None,
        weights_file: str | None,
    ):
        self.model_id = model_id
        self.device = device
        self.weights_dir = weights_dir
        self.weights_file = weights_file
        self.weight_stamp = _weight_stamp(weights_file)
        self._proc: subprocess.Popen | None = None
        self._process_tree = ExitStack()
        self._lock = threading.Lock()
        self._stderr_tail: list[str] = []
        self._stderr_thread: threading.Thread | None = None
        self._actual_device = device
        self._runtime = {}
        self._worker_pid = None
        self.last_used = 0.0
        self.vram_gb: float = 0.0
        self.vram_free_bytes: int | None = None
        self.vram_cached_bytes: int | None = None
        self.recommend_batch: int = 1

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    @staticmethod
    def _drain_stderr(stream, tail: list[str]) -> None:
        for text in stderr_lines(stream):
            tail.append(text)
            del tail[:-80]

    def _report(self, stage, error, code=None):
        model_failure(self.model_id, stage, error, device=self._actual_device,
                      exit_code=code, stderr="\n".join(self._stderr_tail))

    def _readline_with_timeout(self, deadline: _WorkerDeadline, trace: ModelTrace | None = None) -> str:
        proc = self._proc
        if proc is None or proc.stdout is None:
            raise MattingError("抠图常驻进程未启动")

        result_q: queue.Queue = queue.Queue(maxsize=1)

        def _reader():
            try:
                while True:
                    line = proc.stdout.readline()
                    if trace and line.startswith('{"event":"matting_stage",') and len(line) <= 512:
                        try:
                            event = json.loads(line)
                            deadline.advance(event.get("stage"))
                            if trace.active:
                                trace.mark(event)
                        except (ValueError, TypeError):
                            pass
                        continue
                    result_q.put(("ok", line))
                    return
            except Exception as e:
                result_q.put(("err", e))

        threading.Thread(
            target=_reader, name="matting-stdout", daemon=True
        ).start()
        while True:
            remaining = deadline.wait_seconds()
            try:
                kind, payload = result_q.get(timeout=trace.wait(remaining) if trace else remaining)
                break
            except queue.Empty:
                if trace and time.monotonic() < deadline.end:
                    trace.heartbeat()

        if kind == "err":
            raise MattingError(f"读取抠图进程输出失败: {payload}") from payload

        if not payload:
            code = proc.poll()
            tail = "\n".join(self._stderr_tail[-8:])
            raise MattingError(
                f"抠图常驻进程已退出 (code={code})"
                + (f"\n{tail}" if tail else "")
            )
        return payload

    def _read_json_line(self, timeout: float, trace: ModelTrace | None = None, *, cpu_progress=False) -> dict:
        deadline = _WorkerDeadline(timeout, cpu_progress=cpu_progress)
        last_text = ""
        # 最多跳过若干非 JSON 行（库偶发打印到 stdout）
        for _ in range(32):
            line = self._readline_with_timeout(deadline, trace)
            text = line.strip()
            if not text:
                continue
            last_text = text
            if text.startswith("{") and text.endswith("}"):
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict):
                    return data
        raise MattingError(f"抠图进程返回非 JSON: {last_text[:300]}")

    def start(self, ready_timeout: float = _SERVE_READY_TIMEOUT) -> None:
        if self.alive:
            return
        self.close()
        self.last_used = 0.0

        py = _ensure_model_env_ready(self.model_id)
        _launch_on_device(self.model_id, self.device, lambda dev: self._start(py, dev, ready_timeout))

    def _start(self, py: Path, device: str, ready_timeout: float) -> None:
        self._actual_device = device
        script = _resolve_worker_script(self.model_id)
        cmd = [
            str(py),
            str(script),
            "--serve",
            "--device", device,
        ]
        if self.weights_dir:
            cmd.extend(["--weights-dir", self.weights_dir])
        if self.weights_file:
            cmd.extend(["--weights-file", self.weights_file])

        try:
            self._proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env={**_worker_env(self.model_id, device),
                     "PF_MATTING_TRACE": "1" if self.model_id == "ben3" or tracing_enabled() else "0"},
                creationflags=_creationflags(),
                bufsize=1,
            )
        except Exception as e:
            model_failure(self.model_id, "start", e, device=device)
            raise MattingError(f"启动抠图常驻进程失败: {e}") from e

        # Windows 虚拟环境可能另起 Python 进程。持有 Job 直到关闭会话或引擎退出。
        if os.name == "nt":
            try:
                self._process_tree.enter_context(managed_tree(self._proc))
            except OSError as exc:
                # 受限环境可能不允许嵌套 Job，保留原有的单进程清理。
                model_failure(self.model_id, "process_tree", exc, device=device)

        self._stderr_tail = []
        self._stderr_thread = threading.Thread(
            target=self._drain_stderr, args=(self._proc.stderr, self._stderr_tail),
            name=f"matting-stderr-{self.model_id}", daemon=True
        )
        self._stderr_thread.start()

        self._runtime = {}
        self._worker_pid = getattr(self._proc, "pid", None)
        trace = ModelTrace(self.model_id, self._worker_pid, "load", ready_timeout, self.device, device, self._runtime)
        try:
            ready = self._read_json_line(ready_timeout, trace)
        except Exception as exc:
            trace.record("timeout" if isinstance(exc, MattingTimeout) else "failed")
            self.close(stage="start", error=exc)
            raise

        if not ready.get("ok") or ready.get("event") != "ready":
            trace.record("failed")
            err = ready.get("error") or "模型加载失败"
            self.close(stage="start", error=err)
            if ready.get("cuda_probe_failed") is True:
                raise CudaProbeError(err)
            err = _diagnose_worker_failure(self.model_id, str(err))
            raise MattingError(f"抠图失败 ({self.model_id}): {err}")

        self._actual_device = str(ready.get("device") or device)
        if type(ready.get("worker_pid")) is int:
            self._worker_pid = ready["worker_pid"]
            trace.worker(self._worker_pid)
        if isinstance(ready.get("runtime"), dict):
            for field in ("python", "torch", "transformers", "ben3", "ben2", "threads",
                          "interop_threads", "cuda_build", "gpu"):
                value = ready["runtime"].get(field)
                if type(value) is int or (type(value) is str and len(value) <= 128):
                    self._runtime[field] = value
            self._runtime["vram_gb"] = ready.get("vram_gb")
        trace.record("ready", reply=ready)
        self._record_memory(ready)
        self.last_used = time.monotonic()
        with _verified_lock:
            _verified_model_envs.setdefault(self.model_id, "")

    def _record_memory(self, meta: dict) -> None:
        try:
            self.vram_gb = float(meta.get("vram_gb") or 0.0)
        except (TypeError, ValueError):
            self.vram_gb = 0.0
        self.recommend_batch = 1
        self.vram_free_bytes = self.vram_cached_bytes = None
        if self._actual_device != "cuda":
            return
        free, cache = meta.get("vram_free_bytes"), meta.get("vram_cached_bytes")
        if not all(type(n) is int and n >= 0 for n in (free, cache)):
            return
        self.vram_free_bytes, self.vram_cached_bytes = free, cache
        size = meta.get("recommend_batch")
        if type(size) is int:
            self.recommend_batch = max(1, min(size, _MAX_BATCH))

    def batch_limit(self, *, refresh: bool = True) -> int:
        """显存查询和推理共用一把锁，避免两个请求读到彼此的响应。"""
        if self._actual_device != "cuda" or not self.alive:
            return 1
        with self._lock:
            if refresh:
                try:
                    self._record_memory(self._send_and_recv({"cmd": "ping"}, 5.0))
                except MattingError:
                    self._record_memory({})
            cap = get_batch_cap(self.model_id, device=self.device, weights_dir=self.weights_dir,
                                weights_file=self.weights_file)
            return min(self.recommend_batch, cap or _MAX_BATCH)

    def _send_and_recv(self, req: dict, timeout: float | None) -> dict:
        assert self._proc is not None and self._proc.stdin is not None
        cpu_progress = (timeout is None and req["cmd"] == "infer" and
                        self.model_id == "ben3" and self._actual_device == "cpu")
        if timeout is None:
            timeout = _INFER_TIMEOUT
        trace = None
        if req["cmd"] in ("infer", "infer_batch"):
            items = req.get("items") or [req]
            trace = ModelTrace(self.model_id, self._worker_pid, req["cmd"], timeout,
                               self.device, self._actual_device, self._runtime, count=len(items),
                               guided=[bool(item.get("guide")) for item in items],
                               hypothesis=req.get("hypothesis", "auto"), refine=bool(req.get("refine")),
                               **({"max_timeout_s": _BEN3_CPU_LIMIT} if cpu_progress else {}))
        try:
            self._proc.stdin.write(json.dumps(req, ensure_ascii=False) + "\n")
            self._proc.stdin.flush()
        except Exception as e:
            if trace:
                trace.record("failed")
            self.close(stage="send", error=e)
            raise MattingError(f"向抠图进程发送请求失败: {e}") from e

        try:
            resp = self._read_json_line(timeout, trace, cpu_progress=cpu_progress)
        except InterruptedError:
            if trace:
                trace.record("cancelled")
            self.close(force=True)
            raise
        except MattingError as exc:
            if trace:
                # 超时先取进程资源与最后阶段。等 close() 后再取时，子进程可能已经退出。
                trace.record("timeout" if isinstance(exc, MattingTimeout) else "failed")
            self.close(stage=req["cmd"], error=exc)
            raise

        if trace:
            trace.record("ok" if resp.get("ok") else "failed", reply=resp)
        if not resp.get("ok"):
            err = resp.get("error") or "未知错误"
            oom = resp.get("oom")
            if not isinstance(oom, bool):
                oom = _error_looks_oom(str(err))
            if _is_import_failure(str(err)):
                self.close(stage=req["cmd"], error=err)
                err = _diagnose_worker_failure(self.model_id, str(err))
            else:
                self._report(req["cmd"], err)
            raise MattingError(
                f"抠图失败 ({self.model_id}): {err}", oom=oom
            )
        self.last_used = time.monotonic()
        return resp

    def infer(
        self,
        input_path: Path,
        output_path: Path,
        *,
        refine: bool = False,
        return_mask: bool = False,
        hypothesis: int | None = None,
        guide_path: Path | None = None,
        timeout: float | None = None,
    ) -> dict:
        with self._lock:
            if not self.alive:
                self.start()

            resp = self._send_and_recv(
                {
                    "cmd": "infer",
                    "input": str(input_path),
                    "output": str(output_path),
                    "refine": bool(refine),
                    "return_mask": bool(return_mask),
                    **({"hypothesis": hypothesis} if hypothesis is not None else {}),
                    **({"guide": str(guide_path)} if guide_path else {}),
                },
                timeout,
            )

            if not output_path.is_file():
                raise MattingError("抠图子进程未生成输出文件")

            if "device" not in resp and self._actual_device:
                resp = dict(resp)
                resp["device"] = self._actual_device
            return resp

    def infer_batch(
        self,
        items: list[tuple[Path, Path]],
        *,
        return_mask: bool = True,
        hypothesis: int | None = None,
        guide_paths: list[Path | None] | None = None,
        timeout: float | None = None,
    ) -> dict:
        """
        真 batch：一次 forward 处理多张（仅 mask 路径）。
        items: [(input_path, output_path), ...]
        """
        if not items:
            raise MattingError("infer_batch items 为空")
        n = len(items)
        t = float(timeout if timeout is not None else max(_INFER_TIMEOUT, n * 180))

        with self._lock:
            if not self.alive:
                self.start()

            payload_items = [
                {"input": str(inp), "output": str(outp)} for inp, outp in items
            ]
            if guide_paths is not None:
                for item, path in zip(payload_items, guide_paths, strict=True):
                    if path:
                        item["guide"] = str(path)
            resp = self._send_and_recv(
                {
                    "cmd": "infer_batch",
                    "return_mask": bool(return_mask),
                    "refine": False,
                    "items": payload_items,
                    **({"hypothesis": hypothesis} if hypothesis is not None else {}),
                },
                t,
            )

            for _, outp in items:
                if not Path(outp).is_file():
                    raise MattingError(f"抠图子进程未生成输出文件: {outp}")

            if "device" not in resp and self._actual_device:
                resp = dict(resp)
                resp["device"] = self._actual_device
            return resp

    def close(self, *, stage="exit", error=None, force=False) -> None:
        proc = self._proc
        self._proc = None
        if proc is None:
            return
        tree = self._process_tree.pop_all()
        code = proc.poll()
        try:
            if not force and code is None and proc.stdin:
                try:
                    proc.stdin.write(
                        json.dumps({"cmd": "shutdown"}, ensure_ascii=False) + "\n"
                    )
                    proc.stdin.flush()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
        finally:
            try:
                if proc.poll() is None:
                    proc.kill()
            except Exception:
                pass
            tree.close()
            # Windows 的 kill 只发出终止请求。等进程句柄就绪再结束本次会话。
            if proc.poll() is None:
                try:
                    proc.wait(timeout=1)
                except (OSError, subprocess.TimeoutExpired):
                    pass
            if self._stderr_thread is not None and self._stderr_thread.is_alive():
                self._stderr_thread.join(timeout=.25)
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                try:
                    if stream:
                        stream.close()
                except Exception:
                    pass
            if error is not None or code:
                self._report(stage, error or "进程意外退出", code if code is not None else proc.poll())


def _get_or_create_session(
    model_id: str,
    *,
    device: str,
    weights_dir: str | None,
    weights_file: str | None,
) -> _PersistentMattingWorker:
    key = _session_key(model_id, device, weights_dir, weights_file)
    with _sessions_lock:
        w = _sessions.get(key)
        # 同一路径的权重被替换时，常驻进程中的参数也必须重新加载。
        if w is not None and w.alive and w.weight_stamp == _weight_stamp(weights_file):
            return w
        if w is not None:
            try:
                w.close()
            except Exception:
                pass
        w = _PersistentMattingWorker(
            model_id,
            device=device,
            weights_dir=weights_dir,
            weights_file=weights_file,
        )
        _sessions[key] = w
        return w


def _run_worker_oneshot(
    model_id: str,
    input_path: Path,
    output_path: Path,
    *,
    device: str,
    refine: bool,
    return_mask: bool = False,
    hypothesis: int | None = None,
    guide_path: Path | None = None,
    weights_dir: str | None,
    weights_file: str | None,
    timeout: int | None = _INFER_TIMEOUT,
) -> dict:
    """兼容回退：每张图独立子进程（不复用模型）。"""
    py = _ensure_model_env_ready(model_id)
    script = _resolve_worker_script(model_id)
    cmd = [
        str(py),
        str(script),
        "--input", str(input_path),
        "--output", str(output_path),
    ]
    if refine:
        cmd.append("--refine")
    if return_mask:
        cmd.append("--return-mask")
    if hypothesis is not None:
        cmd.extend(["--hypothesis", str(hypothesis)])
    if guide_path:
        cmd.extend(["--guide", str(guide_path)])
    if weights_dir:
        cmd.extend(["--weights-dir", weights_dir])
    if weights_file:
        cmd.extend(["--weights-file", weights_file])

    def launch(dev):
        trace = ModelTrace(model_id, None, "oneshot", timeout, device, dev, {}, count=1,
                           guided=[bool(guide_path)], refine=refine,
                           hypothesis=hypothesis if hypothesis is not None else "auto")
        try:
            result = _run_oneshot_process(model_id, cmd, dev, output_path, timeout)
        except Exception as exc:
            trace.record("timeout" if isinstance(exc, MattingTimeout) else "failed")
            raise
        trace.record("ok", reply=result)
        return result

    return _launch_on_device(model_id, device, launch)


def _run_oneshot_process(model_id: str, cmd: list[str], device: str, output_path: Path,
                         timeout: int | None) -> dict:
    try:
        proc = subprocess.run(
            [*cmd, "--device", device],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            env=_worker_env(model_id, device),
            creationflags=_creationflags(),
        )
    except subprocess.TimeoutExpired as e:
        model_failure(model_id, "oneshot", "timeout", device=device, stderr=e.stderr)
        raise MattingTimeout(f"抠图超时（>{timeout}s）") from e
    except Exception as e:
        model_failure(model_id, "oneshot", e, device=device)
        raise MattingError(f"启动抠图子进程失败: {e}") from e

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()
    meta_out: dict = {}
    if stdout:
        for line in reversed(stdout.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    meta_out = json.loads(line)
                    break
                except json.JSONDecodeError:
                    pass

    if proc.returncode != 0:
        err = meta_out.get("error") if isinstance(meta_out, dict) else None
        model_failure(model_id, "oneshot", err or "进程意外退出",
                      device=device, exit_code=proc.returncode, stderr=stderr)
        detail = err or stderr or stdout or f"exit={proc.returncode}"
        if meta_out.get("cuda_probe_failed") is True:
            raise CudaProbeError(detail)
        detail = _diagnose_worker_failure(model_id, str(detail))
        raise MattingError(f"抠图失败 ({model_id}): {detail}")

    if not output_path.is_file():
        model_failure(model_id, "oneshot", "未生成输出文件", device=device, stderr=stderr)
        raise MattingError("抠图子进程未生成输出文件")

    with _verified_lock:
        _verified_model_envs.setdefault(model_id, "")

    return meta_out if isinstance(meta_out, dict) else {}


def _run_worker(
    model_id: str,
    input_path: Path,
    output_path: Path,
    *,
    device: str,
    refine: bool,
    return_mask: bool = False,
    hypothesis: int | None = None,
    guide_path: Path | None = None,
    weights_dir: str | None,
    weights_file: str | None,
    timeout: int | None = None,
) -> dict:
    """优先常驻 worker；启动失败时回退一次性进程。"""
    try:
        session = _get_or_create_session(
            model_id,
            device=device,
            weights_dir=weights_dir,
            weights_file=weights_file,
        )
        return session.infer(
            input_path,
            output_path,
            refine=refine,
            return_mask=return_mask,
            hypothesis=hypothesis,
            guide_path=guide_path,
            timeout=timeout,
        )
    except (MattingError, InterruptedError):
        raise
    except Exception:
        # 非预期异常：关掉坏会话，回退 oneshot
        key = _session_key(model_id, device, weights_dir, weights_file)
        with _sessions_lock:
            w = _sessions.pop(key, None)
        if w is not None:
            try:
                w.close()
            except Exception:
                pass
        return _run_worker_oneshot(
            model_id,
            input_path,
            output_path,
            device=device,
            refine=refine,
            return_mask=return_mask,
            hypothesis=hypothesis,
            guide_path=guide_path,
            weights_dir=weights_dir,
            weights_file=weights_file,
            timeout=timeout if timeout is not None else _INFER_TIMEOUT,
        )


def _prepare_rgb_for_matting(img: Image.Image) -> Image.Image:
    """与 worker 一致：RGBA 贴白底转 RGB，供缩略图推理。"""
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.getchannel("A"))
        return bg
    if img.mode == "LA":
        rgba = img.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    if img.mode != "RGB":
        return img.convert("RGB")
    return img


def _downscale_for_inference(
    img: Image.Image,
    max_side: int = _INFER_MAX_SIDE,
) -> tuple[Image.Image, tuple[int, int], bool]:
    """
    生成与 BEN2 内部等价的推理输入，降低临时文件 I/O。

    BEN2 的 rgb_loader 会把任意尺寸 LANCZOS 到 1024×1024（可变形）。
    此处对「超过 1024 边」的图预先做到同样的 1024×1024，使网络输入与旧路径一致，
    同时避免把 4K/8K 全图写入临时 PNG。

    返回 (推理用图, 原尺寸(w,h), 是否做了预缩放)。
    """
    w, h = img.size
    if w <= 0 or h <= 0:
        raise MattingError(f"无效图片尺寸: {img.size}")
    # 已是模型输入尺寸，或两边都不超过 1024（小图 I/O 可忽略）
    if (w, h) == (max_side, max_side):
        return img, (w, h), False
    if w <= max_side and h <= max_side:
        return img, (w, h), False
    # 与 BEN2 rgb_loader_refiner 完全一致：直接 LANCZOS → 1024×1024
    small = img.resize((max_side, max_side), resample=Image.Resampling.LANCZOS)
    return small, (w, h), True


def _compose_with_mask(
    original: Image.Image,
    mask: Image.Image,
    target_size: tuple[int, int] | None = None,
) -> Image.Image:
    """
    将 mask 贴到原图，得到 RGBA。原图 RGB 像素保持不变。
    """
    ow, oh = target_size if target_size else original.size
    if mask.mode in ("RGBA", "LA"):
        mask = mask.getchannel("A")
    elif mask.mode != "L":
        mask = mask.convert("L")

    if mask.size != (ow, oh):
        # 双线性放大 Alpha，与 BEN2 postprocess 的 bilinear 思路一致
        mask = mask.resize((ow, oh), resample=Image.Resampling.BILINEAR)

    base = original
    if base.size != (ow, oh):
        # 正常路径不会发生；兜底保持尺寸一致
        base = base.resize((ow, oh), resample=Image.Resampling.LANCZOS)

    # 只修改新建图像。保留透明像素的隐藏颜色，不再拆分所有通道后合成。
    out = base.copy() if base.mode in ("RGB", "RGBA") else base.convert("RGBA")
    out.putalpha(mask)
    if base.mode != "RGB":
        # 原来的 merge 不携带源图元数据，避免把原透明色等信息带到新图。
        out.info.clear()
    return out


def remove_background(
    img: Image.Image,
    model_id: str | None = None,
    refine_foreground: bool = False,
    device: str | None = None,
    *,
    hypothesis: int | None = None,
    guide: MattingGuide | None = None,
) -> Image.Image:
    """
    对单张图片抠图，返回带 Alpha 的 RGBA 图。
    BEN3 可指定候选蒙版 0、1、2，None 按模型评分自动选择。

    默认（非 refine）：
      预缩放至 1024×1024（与 BEN2 内部一致）→ worker 只回 mask → 主进程贴回原图像素
    refine：
      全尺寸输入 → worker 回 RGBA（边缘精炼会改前景色，需原图分辨率）
    """
    mgr = get_matting_manager()
    mid = model_id or mgr.get_default_model_id()
    _validate_hypothesis(mid, hypothesis)
    if mid != "ben3" or hypothesis is not None:
        guide = None
    meta = get_model_info(mid)
    if meta is None:
        raise MattingError(f"未知抠图模型: {mid}")

    if not mgr.is_ready(mid):
        raise MattingError(
            f"模型 {meta.name} 权重尚未就绪。请到「配置 → 抠图模型配置」下载或指定本地路径。\n"
            f"模型地址: {meta.page_url}"
        )

    dev = resolve_device(device)
    weight_file = mgr.resolve_weight_file(mid)
    model_dir = mgr.resolve_model_dir(mid)

    refine = bool(refine_foreground)
    # 非 refine 走 mask-only + 预缩放；refine 保持全尺寸 RGBA
    use_mask_path = not refine

    tmp_dir = Path(tempfile.mkdtemp(prefix="pixelflow_matting_"))
    in_path = tmp_dir / "input.png"
    out_path = tmp_dir / ("mask.png" if use_mask_path else "output.png")
    try:
        orig_size = img.size
        if use_mask_path:
            rgb = _prepare_rgb_for_matting(img)
            send_img, orig_size, _scaled = _downscale_for_inference(rgb)
            # 临时文件只读一次，沿用分组路径的无损快速压缩。
            send_img.save(in_path, format="PNG", compress_level=1)
        else:
            save_img = img
            if save_img.mode not in ("RGB", "RGBA", "L", "LA"):
                save_img = save_img.convert("RGBA")
            save_img.save(in_path, format="PNG", compress_level=1)

        meta_out = _run_worker(
            mid,
            in_path,
            out_path,
            device=dev,
            refine=refine,
            return_mask=use_mask_path,
            hypothesis=hypothesis,
            guide_path=guide.save(in_path) if guide else None,
            weights_dir=str(model_dir) if model_dir else None,
            weights_file=str(weight_file) if weight_file else None,
        )

        if guide:
            guide.record(meta_out)
        if use_mask_path:
            return _compose_with_mask(img, _load_mask_file(out_path), target_size=orig_size)

        with Image.open(out_path) as result:
            return result.convert("RGBA")
    finally:
        try:
            for p in tmp_dir.glob("*"):
                p.unlink(missing_ok=True)
            tmp_dir.rmdir()
        except Exception:
            pass


def _load_mask_file(path: Path) -> Image.Image:
    # 兼容旧 worker 忽略 return_mask、直接返回带 Alpha 图片的情况。
    with Image.open(path) as result:
        if result.mode in ("RGBA", "LA"):
            return result.getchannel("A")
        return result.convert("L")


def _cleanup_tmp_dir(tmp_dir: Path) -> None:
    try:
        for p in tmp_dir.glob("*"):
            p.unlink(missing_ok=True)
        tmp_dir.rmdir()
    except Exception:
        pass


def _run_mask_batch_once(
    model_id: str,
    pairs: list[tuple[Path, Path]],
    *,
    device: str,
    weights_dir: str | None,
    weights_file: str | None,
    hypothesis: int | None = None,
    guide_paths: list[Path | None] | None = None,
) -> dict:
    """向常驻 worker 发 infer_batch；失败时按张回退。"""
    t = max(_INFER_TIMEOUT, len(pairs) * 180)
    try:
        session = _get_or_create_session(
            model_id,
            device=device,
            weights_dir=weights_dir,
            weights_file=weights_file,
        )
        return session.infer_batch(pairs, return_mask=True, hypothesis=hypothesis,
                                   guide_paths=guide_paths, timeout=t)
    except MattingError:
        raise
    except Exception as e:
        # 非预期：整批按张 oneshot
        raise MattingError(str(e)) from e


def remove_background_batch(
    images: list[Image.Image],
    model_id: str | None = None,
    refine_foreground: bool = False,
    device: str | None = None,
    batch_size: int | None = None,
    *,
    hypothesis: int | None = None,
    guides: list[MattingGuide | None] | None = None,
    batch_sizes: list[int] | None = None,
) -> list[Image.Image]:
    """
    批量抠图，返回与输入等长的 RGBA 列表。

    - refine=True 或 batch_size=1：逐张 remove_background
    - 否则：预缩放 + 真 tensor micro-batch；OOM 时逐级缩小批量重试并记住上限
    - BEN3 默认每张自动选择，显式指定候选编号时整批共用该编号
    - 可传入 batch_sizes 接收每张图实际成功的推理批量，包含拆批和单张回退
    单张失败不会静默吞掉：整批按当前策略抛错或由调用方拆分处理。
    """
    if batch_sizes is not None:
        batch_sizes[:] = [1] * len(images)
    if guides is not None and len(guides) != len(images):
        raise MattingError("引导图数量与抠图输入不符")
    if not images:
        return []

    mgr = get_matting_manager()
    mid = model_id or mgr.get_default_model_id()
    _validate_hypothesis(mid, hypothesis)

    if mid != "ben3" or hypothesis is not None:
        guides = None

    def single(index: int) -> Image.Image:
        # CPU、尾批、失败回退均应沿用同一模型和候选编号。
        if batch_sizes is not None:
            batch_sizes[index] = 1
        return remove_background(
            images[index], model_id=mid, refine_foreground=refine_foreground,
            device=device, hypothesis=hypothesis, guide=guides[index] if guides else None,
        )

    if refine_foreground or len(images) == 1:
        return [single(i) for i in range(len(images))]

    meta = get_model_info(mid)
    if meta is None:
        raise MattingError(f"未知抠图模型: {mid}")
    if not mgr.is_ready(mid):
        raise MattingError(
            f"模型 {meta.name} 权重尚未就绪。请到「配置 → 抠图模型配置」下载或指定本地路径。\n"
            f"模型地址: {meta.page_url}"
        )

    dev = resolve_device(device)
    weight_file = mgr.resolve_weight_file(mid)
    model_dir = mgr.resolve_model_dir(mid)
    wdir = str(model_dir) if model_dir else None
    wfile = str(weight_file) if weight_file else None

    # 预热会话以拿到真实 device / vram
    try:
        session = _get_or_create_session(
            mid, device=dev, weights_dir=wdir, weights_file=wfile
        )
        if not session.alive:
            session.start()
    except MattingError:
        # 会话起不来则逐张（oneshot 回退在 remove_background 内）
        return [single(i) for i in range(len(images))]

    bs = _MAX_BATCH
    if batch_size is not None:
        bs = max(1, min(int(batch_size), _MAX_BATCH))
        # 显式 batch 仍受本会话 OOM 上限约束
        cap = get_batch_cap(mid, device=dev, weights_dir=wdir, weights_file=wfile)
        if cap is not None:
            bs = min(bs, cap)

    if str(session._actual_device).lower() == "cpu":
        bs = 1

    results: list[Image.Image | None] = [None] * len(images)
    idx = 0
    n = len(images)

    while idx < n:
        chunk_n = min(bs, n - idx)
        if batch_size is None and chunk_n > 1:
            # 预取时的估算可能已过时，送入模型前重新检查。下一批可以随余量恢复。
            if not session.alive:
                # OOM 后实际推理已切换到重建的进程，旧进程的快照不能再用。
                session = _get_or_create_session(
                    mid, device=dev, weights_dir=wdir, weights_file=wfile
                )
            chunk_n = min(chunk_n, session.batch_limit())
        chunk_imgs = images[idx : idx + chunk_n]
        chunk_indices = list(range(idx, idx + chunk_n))

        if chunk_n == 1:
            results[idx] = single(idx)
            idx += 1
            continue

        # 准备临时文件
        tmp_dir = Path(tempfile.mkdtemp(prefix="pixelflow_matting_b_"))
        pairs: list[tuple[Path, Path]] = []
        guide_paths: list[Path | None] = []
        orig_sizes: list[tuple[int, int]] = []
        try:
            for j, im in enumerate(chunk_imgs):
                rgb = _prepare_rgb_for_matting(im)
                send_img, osize, _ = _downscale_for_inference(rgb)
                orig_sizes.append(osize)
                in_p = tmp_dir / f"in_{j:03d}.png"
                out_p = tmp_dir / f"mask_{j:03d}.png"
                # 模型进程读取完立即丢弃，临时 PNG 用快速无损压缩减少 GPU 等待。
                send_img.save(in_p, format="PNG", compress_level=1)
                pairs.append((in_p, out_p))
                if guides:
                    guide = guides[idx + j]
                    guide_paths.append(guide.save(in_p) if guide else None)

            cur_bs = chunk_n
            offset = 0
            # 3 降到 2 时剩余一张留给下一轮凑批。真正的单张尾批走 single。
            while offset + cur_bs <= chunk_n:
                sub = pairs[offset : offset + cur_bs]
                sub_imgs = chunk_imgs[offset : offset + cur_bs]
                sub_sizes = orig_sizes[offset : offset + cur_bs]
                sub_idx = chunk_indices[offset : offset + cur_bs]
                try:
                    response = _run_mask_batch_once(
                        mid,
                        sub,
                        device=dev,
                        weights_dir=wdir,
                        weights_file=wfile,
                        hypothesis=hypothesis,
                        guide_paths=guide_paths[offset : offset + cur_bs] if guides else None,
                    )
                    for k, (im0, sz, (_, out_p)) in enumerate(
                        zip(sub_imgs, sub_sizes, sub)
                    ):
                        mask = _load_mask_file(out_p)
                        if guides and (guide := guides[sub_idx[k]]):
                            guide.record(response["items"][k])
                        results[sub_idx[k]] = _compose_with_mask(
                            im0, mask, target_size=sz
                        )
                        if batch_sizes is not None:
                            batch_sizes[sub_idx[k]] = len(sub)
                    offset += cur_bs
                except MattingError as e:
                    if e.oom and len(sub) > 1:
                        new_cap = len(sub) - 1
                        _set_batch_cap(
                            mid,
                            new_cap,
                            device=dev,
                            weights_dir=wdir,
                            weights_file=wfile,
                        )
                        cur_bs = new_cap
                        bs = min(bs, new_cap)
                        # OOM 后会话可能已挂；关掉以便重建
                        try:
                            key = _session_key(mid, dev, wdir, wfile)
                            with _sessions_lock:
                                w = _sessions.pop(key, None)
                            if w is not None:
                                w.close()
                        except Exception:
                            pass
                        continue
                    # 非 OOM 或已是 1：逐张兜底该 sub
                    for index in sub_idx:
                        results[index] = single(index)
                    offset += len(sub_imgs)
        finally:
            _cleanup_tmp_dir(tmp_dir)

        idx += offset

    out_list: list[Image.Image] = []
    for i, r in enumerate(results):
        if r is None:
            # 理论不应发生
            out_list.append(single(i))
        else:
            out_list.append(r)
    return out_list


def ensure_matting_session_ready(
    model_id: str | None = None,
    device: str | None = None,
    *,
    refresh: bool = True,
) -> dict:
    """
    预热常驻推理进程，返回模型、实际设备、显存和建议批量大小。
    """
    mgr = get_matting_manager()
    mid = model_id or mgr.get_default_model_id()
    dev = resolve_device(device)
    weight_file = mgr.resolve_weight_file(mid)
    model_dir = mgr.resolve_model_dir(mid)
    wdir = str(model_dir) if model_dir else None
    wfile = str(weight_file) if weight_file else None
    session = _get_or_create_session(
        mid, device=dev, weights_dir=wdir, weights_file=wfile
    )
    if not session.alive:
        session.start()
        refresh = False  # ready 已带模型加载后的显存快照
    limit = session.batch_limit(refresh=refresh)
    session.last_used = time.monotonic()
    return {
        "model_id": mid,
        "device": session._actual_device,
        "vram_gb": session.vram_gb,
        "vram_free_bytes": session.vram_free_bytes,
        "vram_cached_bytes": session.vram_cached_bytes,
        "recommend_batch": limit,
    }
