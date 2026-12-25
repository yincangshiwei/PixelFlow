"""本机环境配置、能力门禁和可取消的维护子进程。只在新版数据目录落盘。"""
import json
import logging
import os
import platform
import subprocess
import sys
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import config
from core.diagnostics import describe_error, safe_text
from core.matting.model_manager import find_weight_file
from core.matting.model_registry import DEFAULT_MATTING_MODEL, MATTING_MODELS, get_model_info
from core.runtime.env_manager import DEFAULT_GITHUB_PROXY, DEFAULT_PIP_INDEX_URL, TORCH_SETUP_GUIDE
from engine.adapters.maintenance import READ, WRITE
from engine.adapters.maintenance_process import managed_tree
from engine.adapters.maintenance_storage import MaintenanceChange
from engine.adapters.imagesr import ImageSR
from engine.adapters.state import atomic_json, current_version

_BATCH_LEVELS = ("off", "standard", "high")
_IDLE_POLICIES = ("10", "30", "hidden", "off")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


class Runtime:
    def __init__(self, data_dir):
        self.data = data_dir.resolve()
        self.isolated = self.data == Path(config.DATA_DIR).resolve()
        self.root = Path(config.RUNTIME_DIR).parent if self.isolated else self.data
        self.directory = self.root/"runtime"
        self.models = self.root/"models/matting"
        self.default_upscale = self.directory/"upscale/dlss5"
        self.imagesr = ImageSR(self.root)
        self.profile = self.data/"runtime/desktop.json"
        self.settings = dict(python="", mirror=DEFAULT_PIP_INDEX_URL, proxy=DEFAULT_GITHUB_PROXY,
                             model=DEFAULT_MATTING_MODEL, device="auto", **dict.fromkeys(MATTING_MODELS, ""),
                             enginePath="", placeholder=False, skipGpu=False)
        self.settings.update(_read(self.profile))
        legacy_batch = self.settings.pop("autoBatch", None)
        if self.settings.get("batchAcceleration") not in _BATCH_LEVELS:
            self.settings["batchAcceleration"] = "off" if legacy_batch is False else "standard"
        if self.settings.get("mattingIdle") not in _IDLE_POLICIES:
            self.settings["mattingIdle"] = "10"
        self.scan = {}
        self._lock = threading.RLock()
        self.job = None
        self._events = deque(maxlen=120)
        self._thread = self._terminate = None
        self._stop = threading.Event()
        self.recovery_error = ""
        self._recover()

    def _recover(self):
        identity = dict(id=uuid4().hex, action="detect", model=self.settings["model"])
        try:
            change = MaintenanceChange.pending(self.root)
            if not change:
                return
            identity = change.job
            message = "上次环境维护意外中断" + change.restore() + "，请重新检测"
        except (OSError,ValueError,KeyError,TypeError) as exc:
            self.recovery_error = describe_error(exc, action=f"环境恢复未完成，请核对 {self.directory} 下的维护记录和备份，重启后重试。")
            message = self.recovery_error
        self.job = {**identity, "seq":0}
        self._progress(stage="recovery",status="failed",message=message,percent=-1)

    @property
    def busy(self):
        return bool(self._thread and self._thread.is_alive())

    def _weights(self, model, settings=None):
        custom = (settings or self.settings)[model]
        folder = Path(custom) if custom else self.models/model
        return find_weight_file(model, folder)

    def _model_info(self, model, settings=None):
        base = self.directory/"envs"/model
        exe = base/".venv"/("Scripts/python.exe" if os.name=="nt" else "bin/python")
        try:
            state = self.scan.get(model) or _read(base/"env_meta.json")
            if not isinstance(state,dict):
                raise ValueError()
        except (OSError,ValueError) as exc:
            state = {"detail":describe_error(exc, path=base/"env_meta.json", action="本地环境记录不可读，请刷新状态")}
        exists = exe.is_file()
        weight = self._weights(model, settings)
        return {"exists":exists, "ready":bool(exists and state.get("ready") is True and
                not state.get("missing") and not state.get("missing_packages") and not self.recovery_error),
                "env_dir":str(base), "python":str(exe), "default_dir":str(self.models/model),
                "weight":str(weight or ""), "torch":state.get("torch_version",""),
                "cuda":bool(exists and state.get("torch_cuda_available")),
                "detail":safe_text(state.get("detail") or ("已创建，请校验依赖" if exists else "尚未创建环境")),
                "packages":list(get_model_info(model).env_check_packages),
                "install_specs":list(get_model_info(model).env_packages)}

    def get(self):
        with self._lock:
            report = {k:v for k,v in self.scan.items() if k not in MATTING_MODELS}
            return {"settings":self.settings.copy(), "root":str(self.directory), "platform":sys.platform,
                    "system":platform.platform(), "default_engine":str(self.default_upscale),
                    "models":{m:self._model_info(m) for m in MATTING_MODELS},
                    "imagesr":self.imagesr.status(self.settings["device"]),
                    "report":report, "torch_guide":TORCH_SETUP_GUIDE,
                    "job":{**self.job, "events":list(self._events)} if self.job else None}

    def _release_imagesr(self):
        if self.isolated:
            from core.upscale import imagesr
            imagesr.shutdown()

    def _release_dlss(self):
        if self.isolated:
            from core.upscale import dlss5, hardware_gate, upscale_settings
            dlss5.shutdown_upscale_sessions()
            upscale_settings.reset_cache()
            hardware_gate.clear_cache()

    def _sync(self, changed: set[str] | None = None):
        s = self.settings
        rt = self.profile.parent/"runtime_settings.json"
        atomic_json(rt, {**_read(rt),"python_path":s["python"],"pip_index_url":s["mirror"],"github_proxy":s["proxy"]})
        atomic_json(self.data/"models/matting/matting_settings.json", {
            "default_model":s["model"], "device":s["device"],
            "models":{m:{"custom_path":s[m]} for m in MATTING_MODELS},
        })
        atomic_json(self.profile.parent/"upscale_settings.json", {
            "engine":"dlss5","dlss5_dir":s["enginePath"],"allow_unverified_gpu":s["skipGpu"],
            "placeholder_backend":s["placeholder"],
        })
        if self.isolated:
            from core.matting.model_manager import get_matting_manager
            from core.matting.inference import clear_model_cache, resident_matting_model
            from core.runtime.env_manager import get_runtime_manager
            # 写入型维护任务不传 changed，仍完整释放。设置保存只释放受影响的引擎。
            reset_matting = changed is None or bool(changed & {"python", "model", "device"})
            if changed and not reset_matting and changed.intersection(MATTING_MODELS):
                # 预设和单图编辑可以使用非默认模型，按实际驻留的模型判断权重路径。
                session, _ = resident_matting_model()
                reset_matting = bool(session and session["model"] in changed)
            if reset_matting:
                clear_model_cache()
            if changed is None or changed & {"python", "device"}:
                self._release_imagesr()
            if changed is None or changed & {"enginePath", "skipGpu", "placeholder"}:
                self._release_dlss()
            for manager in (get_runtime_manager(),get_matting_manager()):
                manager._settings = manager._load_settings()
            if reset_matting:
                get_runtime_manager().invalidate_caches(all_=True)

    def update(self, patch):
        if self.busy:
            raise ValueError("请先等待维护任务结束")
        for key, value in patch.items():
            if key not in self.settings or type(self.settings[key]) is not type(value):
                raise ValueError("环境配置字段无效")
            if key == "model" and value not in MATTING_MODELS:
                raise ValueError("未知模型")
            if key == "device" and value not in ("cpu","auto","cuda"):
                raise ValueError("仅支持自动、CPU 或 CUDA")
            if key == "batchAcceleration" and value not in _BATCH_LEVELS:
                raise ValueError("批量加速档位无效")
            if key == "mattingIdle" and value not in _IDLE_POLICIES:
                raise ValueError("抠图模型释放选项无效")
            if key in ("mirror","proxy") and value:
                url = urlsplit(value)
                if url.scheme not in ("https","http") or not url.hostname or url.username is not None or url.password is not None \
                        or url.query or url.fragment or any(c.isspace() for c in value):
                    raise ValueError("请指定不含凭据的 HTTP 或 HTTPS 地址")
            if (key in MATTING_MODELS or key in ("python","enginePath")) and value:
                path = Path(value)
                if not path.is_absolute() or path != path.resolve() or not path.exists():
                    raise ValueError(f"请浏览选择有效的本地路径 {path}")
                if key == "enginePath" and not path.is_dir():
                    raise ValueError("请选择运行时目录")
                if key == "python" and not any(p["path"] == value and p["is_64bit"] and p["major"] == 3
                                               and 10 <= p["minor"] <= 12 for p in self.scan.get("pythons", [])):
                    raise ValueError("请从本机检测到的解释器中选择")
        previous = self.settings
        candidate = {**previous,**patch}
        if patch and patch.keys() <= {"batchAcceleration", "mattingIdle"}:
            # 调度与释放偏好只写工作区，不重写模型设置或结束常驻推理进程。
            atomic_json(self.profile, candidate)
            self.settings = candidate
            return self.get()
        if "model" in patch:
            self._check_model(candidate["model"], candidate)
        changed = {key for key in patch if previous[key] != candidate[key]}
        self.settings = candidate
        try:
            self._sync(changed)
            atomic_json(self.profile,self.settings)
        except Exception as exc:
            self.settings = previous
            try:
                self._sync(changed)
            except Exception as restore:
                detail = describe_error(exc, path=self.profile, action="保存本机配置失败")
                fallback = describe_error(restore, action="恢复原配置时也发生错误，请重启后核对设置")
                raise OSError(detail+"\n"+fallback) from exc
            raise
        if {"enginePath","skipGpu"} & changed:
            self.scan.pop("dlss",None)
        return self.get()

    def _check_model(self, model, settings):
        state = self._model_info(model, settings)
        if not state["exists"]:
            raise ValueError(f"{model.upper()} 尚未创建模型环境，请打开抠图模型配置")
        if not state["ready"]:
            raise ValueError("请先校验模型环境与依赖")
        if not state["weight"]:
            raise ValueError(f"未找到 {model.upper()} 权重，请打开抠图模型配置")
        if settings["device"] == "cuda" and not state["cuda"]:
            raise ValueError("当前模型未检测到 CUDA，请验证环境或改用自动模式")
        return state

    def require_model(self, model):
        if not self.isolated:
            raise ValueError("模型推理需要独立的引擎进程")
        if self.busy:
            raise ValueError("正在维护环境，请等待任务结束")
        return self._check_model(model, self.settings)

    def _dlss_snapshot(self, bundle=None):
        checked = self.scan.get("dlss", {})
        files = checked.get("files", ())
        if (not checked.get("ready") or not checked.get("verified") or not files
                or any(f["match"] is not True for f in files)):
            raise ValueError("请在高清放大引擎设置中校验本次运行时文件")
        try:
            versions = {f["path"]:current_version(f["path"]) for f in files}
            paths_changed = bundle is not None and versions.keys() != {f.path for f in bundle.files}
            if paths_changed or any(not f["version_id"] or f["version_id"] != versions[f["path"]] for f in files):
                raise ValueError("放大运行时已变化，请重新校验")
        except (OSError, ValueError):
            self.scan.pop("dlss", None)
            self._release_dlss()
            raise
        return {"backend":"DLSS5", "files":versions}

    def snapshot(self, feature, options):
        if feature == "upscale":
            if options.get("engine") == "imagesr":
                try:
                    return self.imagesr.snapshot(self.settings["device"])
                except ValueError:
                    self._release_imagesr()
                    raise
            if self.settings["placeholder"]:
                return {"backend":"LANCZOS"}
            return self._dlss_snapshot()
        if feature == "transparent_image" and options.get("enable_matting"):
            model = options["matting_model"]
            state = self._model_info(model)
            paths = (str(Path(state["python"]).resolve()), state["weight"])
            return {"backend":model, "device":self.settings["device"],
                    "cuda":state["cuda"], "torch":state["torch"],
                    "files":{p:current_version(p) for p in paths}}
        return {}

    def require_upscale(self, engine="dlss5"):
        if engine=="imagesr":
            if self.busy or self.recovery_error or not self.isolated:
                raise ValueError(self.recovery_error or "ImageSR 需要空闲的独立引擎进程")
            self.snapshot("upscale", {"engine":engine})
            return
        if self.settings["placeholder"]:
            return
        if not self.isolated:
            raise ValueError("放大需要独立的引擎进程")
        from core.upscale.dlss5 import preflight
        if self.busy:
            raise ValueError("正在维护环境，请等待任务结束")
        try:
            _, bundle = preflight({})
        except RuntimeError as exc:
            raise ValueError(str(exc)) from exc
        # 单图应用只经过门禁，不会另建执行计划。
        self._dlss_snapshot(bundle)

    def _progress(self, **row):
        with self._lock:
            row["message"] = safe_text(row.get("message", ""))
            self.job.update(row)
            self.job["seq"] += 1
            stamp = datetime.now()
            path = self.data/"logs/runtime"/(stamp.date().isoformat()+".log")
            event = {**self.job, "time":stamp.isoformat()}
            event.pop("log_error", None)
            self._events.append(event)
            # 只缓存近期进度供轮询；磁盘保留每条记录。限制超长安装器输出，避免撑满协议帧。
            while sum(len(e["message"]) for e in self._events) > 180_000:
                self._events.popleft()
            try:
                path.parent.mkdir(parents=True,exist_ok=True)
                with path.open("a",encoding="utf-8") as file:
                    file.write(json.dumps(event,ensure_ascii=False)+"\n")
            except OSError as exc:
                if not self.job.get("log_error"):
                    logging.getLogger(__name__).warning("本机维护日志写入失败",exc_info=True)
                    self.job["log_error"] = describe_error(exc, path=path, action="本机维护日志写入失败")

    def start(self, action, model=None):
        if model is None:
            model = self.settings["model"]
        if self.busy or action not in READ+WRITE or model not in MATTING_MODELS:
            raise ValueError("环境任务正在运行或命令无效")
        if action == "install_dlss" and self.settings["enginePath"]:
            raise ValueError("安装只写入 PixelFlow 管理的默认目录。请先切回默认路径")
        if action == "download" and self.settings[model]:
            raise ValueError("下载只写入默认目录。请先清空自定义路径")
        if self.recovery_error and action in WRITE:
            raise ValueError(self.recovery_error)
        self._stop.clear()
        self._events.clear()
        self.job = {"id":uuid4().hex,"action":action,"model":model,"stage":"starting","seq":0,
                    "message":"准备运行","percent":0,"status":"running"}
        self._thread = threading.Thread(target=self._work, args=(action,model),daemon=True)
        self._thread.start()
        return self.job.copy()

    def _work(self, action, model):
        change = None
        try:
            if action == "verify_imagesr":
                self._release_imagesr()
            elif action == "verify":
                # 原生会话池按路径复用，同目录更新运行库后校验通过也需要新进程。
                self.scan.pop("dlss", None)
                self._release_dlss()
            if action in WRITE:
                self._sync()
                change = MaintenanceChange(self.root,self.job)
                change.prepare(self._progress,self._stop.is_set)
            if self._stop.is_set():
                raise InterruptedError("已取消维护")
            cmd = [sys.executable]
            if not getattr(sys,"frozen",False):
                cmd += ["-X","utf8","-m","engine"]
            cmd += ["--data-dir",str(self.data),"--resource-root",str(self.root),
                    "--maintenance",action,"--model",model,"--managed"]
            opts = {"creationflags":subprocess.CREATE_NO_WINDOW} if os.name=="nt" else {"start_new_session":True}
            with subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,**opts) as child, \
                    managed_tree(child) as terminate:
                # 子进程在进度通道建立前也可能因权限或导入错误退出。始终并发排空 stderr。
                tail = deque(maxlen=8)
                def drain():
                    for chunk in iter(lambda: child.stderr.read(8192), b""):
                        tail.append(chunk)
                reader = threading.Thread(target=drain,daemon=True)
                reader.start()
                try:
                    with self._lock:
                        self._terminate = terminate
                        try:
                            if not self._stop.is_set():
                                child.stdin.write(b"start\n")
                            child.stdin.close()
                        except BrokenPipeError:
                            # 初始化失败时，继续读取进程的退出码和 stderr。
                            pass
                    for line in child.stdout:
                        record = json.loads(line)
                        if "update" in record:
                            with self._lock:
                                self.scan.update(record["update"])
                        else:
                            self._progress(**record)
                    status = child.wait()
                    reader.join(timeout=2)
                finally:
                    with self._lock:
                        self._terminate = None
            if self._stop.is_set():
                raise InterruptedError("已取消维护")
            if status or self.job["stage"] != "done":
                if self.job["stage"]=="error":
                    raise ValueError(self.job["message"])
                detail = safe_text(b"".join(tail)).strip()
                raise ValueError(f"维护进程异常退出（退出码 {status}）\n{detail or self.job['message']}")
            if change:
                if action=="download" and not self._weights(model):
                    raise ValueError("下载的权重缺失或为空")
                self._sync()
                change.commit()
            self._progress(status="completed",stage="done",message="已完成并复检",percent=100)
        except Exception as exc:
            if self._stop.is_set():
                problem = "已取消维护"
            elif action in WRITE and change is None:
                problem = describe_error(exc, path=self.profile.parent, action="同步环境维护配置失败")
            else:
                problem = describe_error(exc, path=change.path if change else None)
            if action in ("repair","rebuild"):
                self.scan.pop(model, None)
            elif action=="install_dlss":
                self.scan.pop("dlss", None)
            elif action=="install_uv":
                self.scan.pop("uv", None)
            if change:
                try:
                    problem += change.restore()
                except (ValueError,OSError) as err:
                    self.recovery_error = describe_error(err, action=f"恢复失败，备份位置 {change.backup}，请重启后复核。")
                    problem += "，"+self.recovery_error
            self._progress(status="cancelled" if self._stop.is_set() else "failed",
                           message=problem, stage="stopped",percent=-1)

    def cancel(self, id):
        if not self.job or self.job["id"] != id:
            raise ValueError("维护任务已过期")
        with self._lock:
            self._stop.set()
            if self._terminate:
                self._terminate()
        return {"cancelling":self.busy}

    def close(self):
        if self.busy:
            self.cancel(self.job["id"])
            self._thread.join(10)
        if self.isolated:
            from core.matting.inference import shutdown_matting_workers
            from core.upscale.dlss5 import shutdown_upscale_sessions
            from core.upscale import imagesr
            imagesr.shutdown()
            shutdown_matting_workers()
            shutdown_upscale_sessions()
