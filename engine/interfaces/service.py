"""进程组合入口。请求按到达顺序处理，逐图执行由 Batches 独立推进。"""
import hashlib
import logging
import re
from collections import OrderedDict
from dataclasses import asdict
from functools import partial
from pathlib import Path
from core.diagnostics import describe_error

from services.features.transparent_service import FEATURE_ID
from engine.features.registry import Features
from engine.features import file_presets
from engine.adapters.state import current_version
from engine.adapters.runtime import Runtime
from engine.adapters.runtime_monitor import RuntimeMonitor
from engine.adapters.journal import Journal
from engine.adapters.history import History
from engine.adapters.sessions import Sessions
from engine.adapters.previews import Previews
from engine.adapters.materials import Materials
from engine.adapters.single import SingleEdits
from engine.adapters.source_files import create_folder, manage, named_sources
from engine.adapters.paths import io_path, resolved_path
from engine.adapters.presets import Presets
from engine.adapters.migration import Migration
from engine.application.batches import Batches
from engine.application.file_tools import FileTools
from engine.application.workflows import Workflows
from engine.application.output_plan import OutputPolicy
from engine.domain.batch import Plan
from .paging import ResponsePages, fit_page
from .protocol import MAX_BYTES, SPEC, VERSION, encode, request_id, validate

PREVIEW_METHODS = ("preview.request", "result.open", "workflow.open", "runtime.matting")
MATERIAL_CHANGES = ("import.add", "import.references", "import.clear", "import.remove", "import.refresh")


_ID = re.compile(r"[\w.:-]{1,128}")
_CONTEXT = ("feature_id", "entry_id", "job_id", "session_id", "run_id", "node_id", "node", "plan_id")


def failure(key, code, message, request=None):
    if isinstance(message, Exception) and code != "cancelled":
        # 同时覆盖预览排队前的校验失败。只提取已知方法和短标识，不序列化原请求。
        method = request.get("method") if isinstance(request, dict) else None
        if not isinstance(method, str) or method not in SPEC["methods"]:
            method = "-"
        params = request.get("params") if isinstance(request, dict) else None
        ids = {"request_id": key}
        if isinstance(params, dict):
            ids.update((name, params.get(name)) for name in _CONTEXT)
        context = " ".join(f"{name}={value}" for name, value in ids.items()
                           if isinstance(value, str) and _ID.fullmatch(value))
        level = logging.ERROR if code == "internal_error" else logging.DEBUG
        logging.getLogger(__name__).log(level, "请求失败 method=%s %s code=%s",
                                        method, context, code, exc_info=message)
    return {"protocol_version": VERSION, "request_id": key,
            "error": {"code": code, "message": describe_error(message)}}


class Engine:
    def __init__(self, data_dir: Path, send, process=None):
        self.materials = Materials(data_dir)
        self.runtime = Runtime(data_dir)
        self.features = Features(self.runtime)
        self.single = SingleEdits(data_dir, self.materials, self.features)
        ids = self.features.enabled
        self.libraries = {f: Presets(data_dir, f, self.features.normalizer(f)) for f in ids}
        self.presets = self.libraries[FEATURE_ID]
        self.migration = Migration(data_dir, self.libraries)
        # 文件工具仅加入预设接口，不扩展处理器、日志、会话或旧版目录迁移的范围。
        file_data_dir = resolved_path(data_dir)
        self.file_libraries = {f: Presets(file_data_dir, f, partial(file_presets.normalize, f))
                               for f in file_presets.FILE_PRESETS}
        self.journals = {f: Journal(data_dir, f) for f in ids}
        self.journal = self.journals[FEATURE_ID]
        self.history = History(data_dir,ids)
        self.previews = Previews(data_dir, self.materials, self.journals, self.features)
        resumable = {f.id for f in self.features.catalog if f.supports_resume}

        def execute(feature, target, *args, **kwargs):
            # 续跑时可能重新导入过素材，不能只依赖最初规划时的保护集合。
            self.materials.protect_target(target)
            if process is not None:
                return process(target, *args, **kwargs)
            return self.features.process(feature, target, *args, **kwargs)

        def publish(method, event):
            payload = event["payload"]
            if method == "job.event" and event["type"] == "succeeded":
                self.materials.committed(payload.get("path"), payload.get("output_version"))
            elif method == "workflow.event" and event["type"] == "committed":
                self.materials.committed(payload.get("path"), payload.get("version"))
            send({"protocol_version": VERSION, "method": method, "params": event})

        self.batches = Batches(execute, self.journals, lambda e: publish("job.event", e),
                               Sessions(data_dir, self.journals), resumable, self.features.validate_execution,
                               parallel=process is None, features=self.features,
                               protect_target=self.materials.protect_target)
        self.workflows = Workflows(data_dir, self.features, self.materials, lambda e: publish("workflow.event", e))
        self.files = FileTools(self.materials, self.batches.needs_source)
        self.monitor = RuntimeMonitor(self.runtime, self.features.compute,
                                      lambda: self.runtime.busy or self.batches.busy or self.workflows.busy)
        self._plan: Plan | None = None
        self._imports = ResponsePages("entries", "skipped", "references")
        self._outputs = ResponsePages("targets")
        self._receipts = OrderedDict()

    def close(self):
        self.monitor.close()
        self.previews.cancel()
        self.files.close()
        self.workflows.close()
        self.batches.close()
        self.previews.close()
        self.runtime.close()

    def handle(self, message, preview=None):
        key = method = None
        scheduled = preview is not None
        try:
            key = request_id(message)
            method, params = validate(message)
            if method in PREVIEW_METHODS:
                if not scheduled:
                    preview = self.previews.register(params.get("slot"), params.get("revision", 0))
                preview.check()
            disk_change = method == "file.manage" and params["action"] in ("rename", "move", "trash")
            if disk_change or method in MATERIAL_CHANGES or method in ("preset.load", "output.plan"):
                self._plan = None
                self._outputs.pending.clear()
            if method in MATERIAL_CHANGES:
                self._imports.pending.clear()
            if method.startswith("batch.") or method in ("workflow.start","workflow.agentStart","workflow.cancel","workflow.retry"):
                digest = hashlib.sha256(encode(message, canonical=True)).digest()
                if key in self._receipts:
                    saved, reply = self._receipts[key]
                    if saved != digest:
                        raise ValueError("同一请求编号不能用于不同的操作")
                    return reply

            def check_size(data):
                encode({"protocol_version": VERSION, "request_id": key, "result": data})

            result = self._dispatch(method, params.copy(), check_size, preview)
            if preview is not None:
                preview.check()
            reply = {"protocol_version": VERSION, "request_id": key, "result": result}
            if method.startswith("batch.") or method in ("workflow.start","workflow.agentStart","workflow.cancel","workflow.retry"):
                self._receipts[key] = (digest, reply)
                if len(self._receipts) > 1024:
                    self._receipts.popitem(last=False)
            return reply
        except (ValueError, RecursionError) as exc:
            return failure(key, "invalid_request", exc, message)
        except InterruptedError as exc:
            return failure(key, "cancelled" if method in PREVIEW_METHODS else "io_error", exc, message)
        except OSError as exc:
            return failure(key, "io_error", exc, message)
        except Exception as exc:
            return failure(key, "internal_error", exc, message)
        finally:
            if not scheduled and preview is not None:
                self.previews.forget(preview)

    def _dispatch(self, method, params, check_size, preview):
        feature = params.pop("feature_id", FEATURE_ID)
        file_preset = method.startswith("preset.") and feature in self.file_libraries
        if feature not in self.journals and not file_preset:
            raise ValueError("该功能尚未接入无界面引擎")
        params.pop("schema_version", None)
        if method == "files.status":
            return self.files.status(check_size, **params)
        if method == "files.cancel":
            return self.files.cancel(**params)
        if self.files.busy and (method in MATERIAL_CHANGES or method in (
                "file.manage", "file.mkdir", "batch.start", "batch.resume", "output.plan",
                "workflow.plan", "workflow.start", "workflow.retry", "workflow.agentPlan", "workflow.agentStart",
                "runtime.start", "migration.import", "migration.undo", "single.apply", "single.save")):
            raise ValueError("请等待当前任务完成")
        if method in MATERIAL_CHANGES or (method == "file.manage" and params.get("action") in ("rename", "move", "trash")) or method in ("batch.start", "batch.resume",
                "workflow.start", "workflow.retry", "workflow.agentStart", "single.save"):
            self.files.invalidate()
        scheduling = (method == "runtime.update" and params["patch"]
                      and params["patch"].keys() <= {"batchAcceleration", "mattingIdle"})
        if method in MATERIAL_CHANGES or method in ("migration.import","migration.undo","workflow.plan"):
            self.workflows.prepared = None
        if "all_entries" in params:
            if "entry_ids" in params:
                raise ValueError("请在整个素材集合与指定条目之间选择一种范围")
            params["entry_ids"] = self.materials.all_ids(params.pop("all_entries"))
        if method == "output.plan" and "entry_ids" not in params:
            raise ValueError("请指定处理范围")
        if method in ("files.analyze", "files.execute", "files.undo"):
            if self.files.busy or self.batches.busy or self.workflows.busy or self.runtime.busy:
                raise ValueError("请等待当前任务完成")
            if method != "files.analyze":
                self._plan = self.workflows.prepared = None
                self._outputs.pending.clear()
                self._imports.pending.clear()
            return self.files.start(method, params)
        if method in ("batch.start","batch.resume","runtime.update","runtime.start","migration.import","migration.undo") and self.workflows.busy:
            raise ValueError("请等待当前工作流结束")
        if method.startswith("workflow."):
            flow = self.workflows
            if method in ("workflow.start","workflow.retry","workflow.plan","workflow.agentPlan","workflow.agentStart") and (
                    self.batches.busy or self.runtime.busy or flow.busy):
                raise ValueError("请等待当前任务结束")
            if method=="workflow.agentPlan":
                return flow.agent_plan(check_size=check_size, **params)
            if method=="workflow.agentStart":
                return flow.agent_start(**params)
            if method=="workflow.plan":
                if params.pop("selected_all", False):
                    if "selected_ids" in params or "entry_ids" not in params:
                        raise ValueError("全选需要明确素材集合且不能另传勾选项")
                    params["selected_ids"] = params["entry_ids"]
                result = flow.plan(**params)
                check_size(result)
                return result
            if method=="workflow.open":
                return flow.open(self.previews,**params)
            return {"workflow.start":flow.start,"workflow.cancel":flow.cancel,"workflow.retry":flow.retry,
                    "workflow.replay":flow.store.replay,"workflow.snapshot":flow.snapshot,
                    "workflow.list":flow.recent}[method](**params)
        if method == "hello":
            return {"protocol_version": VERSION, "max_bytes": MAX_BYTES}
        if method == "feature.list":
            return {"features": self.features.describe()}
        if method in ("import.add", "import.references"):
            limit = params.pop("page_size", None)
            action = self.materials.add if method == "import.add" else self.materials.references
            return action(**params, check_size=lambda data: self._imports.prepare(data, limit, check_size))
        if method == "import.page":
            return self._imports.read(params["cursor"], check_size)
        if method in ("file.mkdir", "file.manage"):
            if params.get("action") in ("rename", "move", "trash") and (self.batches.busy or self.workflows.busy):
                raise ValueError("请等待当前任务完成")
            if method == "file.mkdir":
                return create_folder(**params)
            if params["action"] in ("rename", "move", "trash"):
                self.workflows.prepared = None
                self._imports.pending.clear()
            return manage(self.materials, **params, pending_source=self.batches.needs_source)
        if method == "import.remove":
            return self.materials.remove(**params)
        if method == "import.refresh":
            return self.materials.refresh(**params, check_size=check_size)
        if method == "single.discard":
            with self.previews.lock:
                return self.single.discard(**params)
        if method == "single.info":
            info = self.single.info(**params)
            if self.batches.needs_source(Path(info["source"])):
                info["allow_overwrite"] = False
            return info
        if method in ("single.apply", "single.save"):
            if self.batches.busy or self.workflows.busy or self.runtime.busy:
                raise ValueError("请等待当前任务完成")
            with self.previews.lock:
                if method == "single.apply":
                    return self.single.apply(feature, **params)
                if self.batches.needs_source(Path(params["target"])):
                    raise ValueError("未完成的批次需要此文件，请另存为")
                result = self.single.save(**params)
                self._plan = None
                self._outputs.pending.clear()
                self.workflows.prepared = None
                return result
        if method == "preview.request":
            edit = params.pop("edit_id", None)
            if edit:
                _, params["base"] = self.single.base(params["entry_id"], params["source_version"], edit)
            return self.previews.request(feature, task=preview, **params)
        if method == "preview.cancel":
            return self.previews.cancel(**params)
        if method == "result.open":
            return self.previews.open(feature, **params)
        if method == "history.list":
            return self.history.list(**params)
        if method == "history.query":
            return self.history.query(**params)
        if method == "session.list":
            return self.batches.summaries()
        if method == "session.snapshot":
            limit = params.pop("limit", None)
            if limit is None:
                return self.batches.snapshot(**params)
            return fit_page(lambda size: self.batches.snapshot(**params, limit=size), limit, check_size)
        if method == "import.clear":
            return self.materials.clear()
        if method == "runtime.get":
            return self.runtime.get()
        if method == "runtime.monitor":
            return self.monitor.snapshot()
        if method == "runtime.visibility":
            return self.monitor.visibility(**params)
        if method == "runtime.matting":
            # 与预览共用单独的任务队列，加载权重时仍可读取状态与处理取消。
            with self.previews.lock:
                preview.check()
                return self.monitor.matting(**params)
        if method == "runtime.cancel":
            return self.runtime.cancel(**params)
        if method in ("runtime.start", "runtime.update"):
            if self.batches.busy:
                raise ValueError("请等待当前图像任务结束")
            if scheduling:
                return self.runtime.update(**params)
            if not self.previews.lock.acquire(blocking=False):
                raise ValueError("预览仍在计算，请在完成后再修改运行环境")
            try:
                result = self.runtime.start(**params) if method == "runtime.start" else self.runtime.update(**params)
                # 未取得预览锁、配置校验失败时，仍应能执行原来的输出清单。
                self._plan = None
                self._outputs.pending.clear()
                self.workflows.prepared = None
                self.previews.images.clear()
                return result
            finally:
                self.previews.lock.release()
        if method == "font.list":
            from engine.adapters.fonts import installed
            return {"families": list(installed())}
        if method == "asset.info":
            from engine.adapters.transparent import load_source
            path = params["path"]
            if not Path(path).is_absolute():
                raise ValueError("请选择本机图片")
            with load_source(path) as image:
                return {"width": image.width, "height": image.height, "version": current_version(path)}
        if method == "metadata.read":
            source, = self.materials.select([params["entry_id"]])
            if current_version(source.path) != params["source_version"]:
                raise ValueError("原图已修改，请刷新原图再读取")
            base = self.single.base(**params)[1][0] if params.get("edit_id") else source.path
            fields = self.features.services["metadata_edit"].load_selected(str(io_path(base)))
            if fields and fields.get("_load_path"):
                fields["_load_path"] = source.path
            return fields
        if method == "migration.latest":
            return {"report":self.migration.latest()}
        if method in ("migration.import","migration.undo"):
            if self.batches.busy:
                raise ValueError("请等待当前任务结束")
            self._plan = None
            self._outputs.pending.clear()
            return (self.migration.import_legacy(**params) if method == "migration.import"
                    else self.migration.undo(**params))
        if method.startswith("preset."):
            library = self.file_libraries[feature] if file_preset else self.libraries[feature]
            # 保存（含导入）也会选中该预设，删除当前预设会回到默认参数。
            changes_options = file_preset and method in ("preset.load", "preset.save", "preset.delete")
            if changes_options and self.files.busy:
                raise ValueError("请等待当前任务完成")
            if file_preset and method != "preset.validate":
                if resolved_path(library.path) != library.path:
                    raise ValueError(f"目录不可用或已重定向 {library.path.parent}")
            commands = {"preset.list": library.list, "preset.save": library.save,
                        "preset.load": library.load, "preset.delete": library.delete,
                        "preset.peek":library.peek, "preset.rename":library.rename,
                        "preset.validate":library.validate}
            result = commands[method](**params)
            if changes_options:
                self.files.invalidate()
            return result
        if method == "output.plan":
            sources = self.materials.select(params["entry_ids"])
            if params.get("output_names"):
                if feature == "img2doc":
                    raise ValueError("合并文档不能逐张指定输出名")
                sources = named_sources(sources, params["output_names"])
            plan = self.features.plan(feature, sources, OutputPolicy(**params["policy"]), params["options"])
            for target in plan.targets:
                self.materials.protect_target(target)

            def check_recoverable(page):
                # 单份排版可能包含大量输入，不能再按目标分割。预留恢复时的参数和状态空间。
                check_size({**page, "policy": asdict(plan.policy), "options": plan.options,
                            "states": {row["entry_id"]: "cancelled" for row in page["targets"]},
                            "next_offset": len(plan.targets)})

            result = self._outputs.prepare(plan.describe(), params.get("page_size"), check_recoverable)
            self._plan = plan
            return result
        if method == "output.page":
            if not self._plan:
                raise ValueError("输出计划已失效，请重新规划")
            return self._outputs.read(params["cursor"], check_size)
        if method == "batch.start":
            if not self._plan or self._plan.plan_id != params.pop("plan_id"):
                raise ValueError("输出计划不存在或已失效，请重新规划")
            if self._outputs.pending:
                raise ValueError("输出清单尚未完整读取，请重新核对")
            receipt = self.batches.start(self._plan, **params)
            self._plan = None
            return receipt
        if method == "batch.cancel":
            return self.batches.cancel(**params)
        if method == "batch.resume":
            return self.batches.resume(**params)
        if method == "job.replay":
            return self.journals[feature].replay(**params)
        raise ValueError("未知的请求方法")
