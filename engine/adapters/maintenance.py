"""维护命令仅在专用子进程执行，入口只允许已注册的动作和模型。"""
import json
import logging
from dataclasses import asdict

import sys
import config
from core.diagnostics import describe_error, safe_text
from core.matting.model_manager import get_matting_manager
from core.matting.model_registry import get_model_info
from core.runtime.env_manager import get_runtime_manager, packages_need_git, plan_torch_install
from core.upscale.hardware_gate import check_engine
from core.upscale.runtime_bundle import inspect_bundle, REQUIRED_FILES, KNOWN_SHA256
from engine.adapters.state import current_version

READ = ("detect", "check_env", "verify", "diagnose", "verify_imagesr")
WRITE = ("install_uv", "repair", "rebuild", "download", "install_dlss", "install_imagesr", "download_imagesr")


def bundle_info(path, verify=False):
    bundle = inspect_bundle(root=path, with_hashes=verify)
    files = {f.rel:f for f in bundle.files}
    items = []
    for key, label, license_name in REQUIRED_FILES:
        f = files.get(key)
        items.append({"name":key,"path":f.path if f else "",
                      "version_id":current_version(f.path) if f and f.exists and verify else "","label":label,"license":license_name,"exists":bool(f and f.exists),
                      "hash":f.sha256 if f else "", "match":f.sha256_match if f else None,
                      "reference":KNOWN_SHA256.get(key, ""), "version":f.version if f else ""})
    return {"files":items, "ready":bundle.ready, "detail":bundle.detail,
            "problems":bundle.problems, "verified":verify}


def run_task(action, model, sink):
    def report(**fields):
        sink.write((json.dumps(fields, ensure_ascii=False, default=str)+"\n").encode("utf-8"))
        sink.flush()

    last_percent = 0

    def progress(stage, percent, message):
        # 安装器和复检都有各自的进度。保留 -1 表示未知，100% 留给主进程提交完成。
        nonlocal last_percent
        if action in WRITE and percent >= 0:
            limit = 96 if action == "install_uv" and stage == "uv" else 98
            percent = last_percent = max(last_percent, min(percent, limit))
        report(stage=stage, percent=percent, message=safe_text(message))

    if action not in READ+WRITE or not get_model_info(model):
        raise ValueError("环境命令无效")
    try:
        rt = get_runtime_manager()
        meta = get_model_info(model)
        if action.endswith("_imagesr"):
            from engine.adapters.imagesr import ImageSR
            ImageSR(config.RUNTIME_DIR.parent).maintain(action, progress, get_matting_manager().get_device_preference())
        if action == "install_uv":
            info = rt.install_uv(progress=progress)
            if not info.found:
                raise RuntimeError("未检测到安装后的 uv")
        if action in ("repair","rebuild"):
            if not rt.resolve_uv(force=True).found:
                raise RuntimeError("请先到开发环境安装 uv")
            if packages_need_git(list(meta.env_packages)) and not rt.resolve_git(force=True).found:
                raise RuntimeError("此模型需要 Git，请先安装并复检")
            status = rt.ensure_model_env(model, python_version=meta.python_version,
                                         progress=progress, force_recreate=False,
                                         device=get_matting_manager().get_device_preference())
            if not status.ready:
                raise RuntimeError(status.detail)
            # ensure_model_env 已完成真实导入与算子校验并写入安装记录。
            report(update={model:asdict(status)})
        if action == "download":
            if not rt.model_python(model):
                raise RuntimeError("请先创建模型环境")
            get_matting_manager()._download_sync(model, progress)
        if action == "install_dlss":
            if sys.platform != "win32":
                raise RuntimeError("DLSS 5 仅支持 Windows")
            from core.upscale.bundle_installer import install_bundle
            path, status = install_bundle(dest_root=config.DLSS5_RUNTIME_DIR, progress=progress)
            if not status.ready:
                raise RuntimeError(status.detail)
        if action in ("diagnose","detect","install_uv"):
            progress("scan", 98 if action == "install_uv" else 15, "检查解释器、uv、Git 与 VC++")
            py = [asdict(p) for p in rt.discover_pythons(force=True) if p.executable_ok]
            uv, git, vc = rt.resolve_uv(force=True), rt.resolve_git(force=True), rt.get_vc_redist(force=True)
            plan = plan_torch_install(force_detect=True)
            report(update={"pythons":py,"uv":asdict(uv),"git":asdict(git),"vc":{**asdict(vc),"display":vc.display},
                           "torch_plan":{"display":plan.display, "gpu":plan.nvidia.display,
                                         "index":plan.index_url, "blocked":not plan.driver_ok}})
            if action == "diagnose":
                progress("diagnose", 40, "生成本机诊断报告")
                report(update={"diagnostics":safe_text(rt.diagnose_text(), 100000)})
        if action == "check_env":
            progress("check", 84, f"检查 {meta.name} 依赖及 CUDA")
            env = rt.get_model_env_status(model, force=True)
            rt.write_env_meta(model, status=env)
            report(update={model:asdict(env)})
            if not env.ready:
                raise RuntimeError(env.detail)
        if action in ("detect","diagnose","verify","install_dlss"):
            progress("gpu", 85, "检查操作系统、显卡与本机运行时")
            gate = check_engine("dlss5",force=True)
            bundle = bundle_info(None, verify=action in ("verify","install_dlss"))
            report(update={"gpu":gate.gpu.display if gate.gpu else "", "unknown_gpu":bool(gate.gpu and not gate.gpu.generation),
                           "dlss":{**bundle, "usable":gate.usable,"reasons":gate.reasons,"warnings":gate.warnings}})
            if action in ("verify","install_dlss") and (not bundle["ready"] or any(f["match"] is False for f in bundle["files"])):
                raise RuntimeError("运行时校验未通过，请检查缺失文件、版本或哈希")
        if action in WRITE:
            report(stage="done", percent=99, message="状态已复检，正在保存设置")
        else:
            progress("done", 100, "操作完成，状态已复检")
    except Exception as exc:
        logging.getLogger(__name__).debug("维护失败 action=%s model=%s", action, model, exc_info=True)
        progress("error", -1, describe_error(exc))
        raise SystemExit(1) from exc
