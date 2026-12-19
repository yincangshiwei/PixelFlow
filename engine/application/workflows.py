"""一个工作流占用一次本机执行权。子节点按依赖、内存预算和并发上限就绪调度。"""
from __future__ import annotations

import logging
from collections import Counter, OrderedDict
from pathlib import Path
from concurrent.futures import FIRST_COMPLETED,ThreadPoolExecutor,wait
from threading import Event,Lock,Thread
from time import monotonic
from core.diagnostics import describe_error
from uuid import uuid4

from engine.adapters.memory import available_bytes
from engine.adapters.materials import Materials
from engine.adapters.output_files import absolute_path
from engine.adapters.resources import cpu_limit,memory_budget
from engine.adapters.state import atomic_json,current_version
from engine.adapters.workflow_artifacts import Artifacts
from engine.adapters.workflow_store import WorkflowStore,now,read
from engine.application.workflow_plan import Planner, SourceProbes
from engine.features.registry import check_resources


def worker_limit(plan,level="standard"):
    # 按每像素 32 字节为色彩转换、蒙版和临时画布留出空间，显存任务另共用独占槽。
    if level=="off":
        return 1
    required = max(96*1024**2,plan.max_pixels*32)
    return max(1,min(plan.concurrency,memory_budget(available_bytes(),level)//required))


def _shares(plan,nodes,models,limit):
    # 在没有在途节点时重算。已完成分支、目录和素材入口不再占用图片处理预算。
    pending = {k for k,state in nodes.items() if state=="waiting"}
    parents = [[p for p in plan.steps[k].parents if p in pending] for k in pending]
    children = Counter(p for group in parents for p in group)
    branches = sum(not group for group in parents)+sum(n-1 for n in children.values())
    # 所有模型节点合计最多占一份，纯模型分支可独用整个预算。
    slots = sum(bool(plan.steps[k].groups) for k in pending-models)+bool(pending & models)
    return max(1,min(limit,branches,slots))


class Workflows:
    def __init__(self,data,features,materials,publish):
        self.store = WorkflowStore(data)
        self.data = data
        self.agent_plans = OrderedDict()
        self.features = features
        self.materials = materials
        self.publish = publish
        self.probes = SourceProbes()
        self.prepared = None
        self.active = None
        self.thread = None

    @property
    def busy(self):
        return self.active is not None

    def plan(self,flow,desktop,concurrency,entry_ids=None,selected_ids=None):
        self.prepared = None
        plan = Planner(self.features,self.materials,self.probes).create(
            flow,entry_ids or [],selected_ids or [],desktop,concurrency)
        self.prepared = plan
        return plan.describe()

    def recent(self):
        return self.store.recent(self.active and self.active["run_id"])

    def agent_plan(self, flow, output_dir, check_size, inputs=None):
        """宿主已逐项确认路径。隔离导入、选区、待执行计划，复用模型与工作流历史。"""
        root = absolute_path(output_dir)
        if Path(output_dir) != root:
            raise ValueError("输出目录已重定向")
        for path in inputs or []:
            if Path(path) != absolute_path(path):
                raise ValueError("素材路径已重定向，请直接指定真实位置")
        material = Materials(self.data, cleanup=False)
        imported = material.add(inputs, lambda _: None) if inputs else {}
        ids = [e["entry_id"] for e in imported.get("entries", [])]
        if inputs and not ids:
            raise ValueError("指定范围没有可用素材，请检查输入路径和格式")
        plan = Planner(self.features, material, self.probes).create(flow, ids, ids, str(root), 2)
        result = plan.describe()
        if not result["outputs"] or plan.overwrites or any(
                root not in absolute_path(path).parents for path in result["outputs"]):
            raise ValueError("Agent 工作流只能在指定输出目录内另存文件")
        result.update(input_count=len(plan.sources), skipped=imported.get("skipped", []),
                      ignored_references=len(imported.get("references", [])))
        check_size(result)
        self.agent_plans[plan.plan_id] = (monotonic(), plan)
        while len(self.agent_plans) > 4:
            self.agent_plans.popitem(last=False)
        return result

    def agent_start(self, plan_id):
        prepared = self.agent_plans.pop(plan_id, None)
        if not prepared or monotonic() - prepared[0] > 600:
            raise ValueError("Agent 工作流清单已失效，请重新规划")
        plan = prepared[1]
        self._validate(plan, False)
        return self._begin(plan)

    def snapshot(self,run_id):
        plan = self.store.plan(run_id)
        state = self.store.state(run_id,self.active and self.active["run_id"])
        return {"state":state,"flow":plan.flow,"plan":plan.describe()}

    def open(self,previews,run_id,path,output_version,revision,viewport,page=0):
        record = next((e["payload"] for e in self.store.events(run_id)
                       if e["type"]=="committed" and e["payload"]["path"]==path
                       and e["payload"]["version"]==output_version),None)
        if not record:
            raise ValueError("未找到工作流成功写出的文件记录")
        return previews.open_file(path,output_version,viewport,revision,page,record)

    def _validate(self,plan,confirmed):
        if self.busy:
            raise ValueError("工作流正在运行")
        if plan.overwrites and not confirmed:
            raise ValueError("请核对工作流覆盖清单后确认")
        for step in plan.steps.values():
            if step.kind in self.features.enabled:
                check_resources(step.resources)
                self.features.preflight(step.kind,step.options)
                runtime = self.features.runtime
                if runtime and runtime.snapshot(step.kind,step.options)!=step.runtime:
                    raise ValueError(step.label+" · 模型、设备或引擎环境已变更")

    def start(self,plan_id,confirm_overwrite=False,name=None):
        plan = self.prepared
        if not plan or plan.plan_id!=plan_id:
            raise ValueError("工作流清单已失效，请重新规划")
        self._validate(plan,confirm_overwrite)
        # 名称仅用于展示和存档，不影响执行指纹。未传入新名称时沿用预检时的名称。
        if name is not None:
            if not isinstance(name,str) or not name.strip() or len(name)>240 or "\0" in name:
                raise ValueError("工作流名称无效")
            plan.flow["name"] = name.strip()
        self.prepared = None
        return self._begin(plan)

    def _begin(self, plan):
        run_id = uuid4().hex
        folder = self.store.start(run_id,plan)
        state = {"run_id":run_id, "attempt":1,"name":plan.flow["name"],"seq":0,
                 "nodes":dict.fromkeys(plan.steps,"waiting")}
        return self._launch(plan,state,{},folder)

    def retry(self,run_id,attempt,execution_key,confirm_overwrite=False):
        plan = self.store.plan(run_id)
        self._validate(plan,confirm_overwrite)
        state = self.store.state(run_id)
        if state["attempt"]!=attempt or state["status"]=="completed":
            raise ValueError("当前轮次已过期或已完成")
        if plan.describe()["execution_key"]!=execution_key:
            raise ValueError("参数或连线已变化，请重新运行")
        folder = self.store.folder(run_id)
        seq,receipts = self.store.resume(run_id)
        for source in plan.sources.values():
            filename = source["path"]
            expected = receipts.get(filename,{}).get("version",source["version"])
            if current_version(filename)!=expected:
                raise ValueError(f"源文件已变化，请重新规划 {filename}")
        state.update(seq=seq,attempt=attempt+1)
        for key,value in state["nodes"].items():
            if value!="success":
                state["nodes"][key]="waiting"
        self.prepared=None
        return self._launch(plan,state,receipts,folder)

    def _launch(self,plan,state,receipts,folder):
        job = {"run_id":state["run_id"],"attempt":state["attempt"]}
        runtime = self.features.runtime
        level = runtime.settings.get("batchAcceleration","standard") if runtime else "standard"
        limit = min(worker_limit(plan,level),cpu_limit(level)) if level!="off" else 1
        state.update(status="running",time=now(),reasons={},origins={},peak=0,concurrency=limit)
        self.store.save(state)
        self.stop = Event()
        self.active = job
        self.thread = Thread(target=self._run,args=(plan,state,receipts,folder,self.stop,level),name="workflow",daemon=True)
        self.thread.start()
        return job

    def cancel(self,run_id,attempt):
        if self.active!={"run_id":run_id,"attempt":attempt}:
            raise ValueError("工作流未运行或轮次已变化")
        self.stop.set()
        return {"cancelling":True}

    def close(self):
        if self.active:
            self.stop.set()
        if self.thread:
            self.thread.join()

    def _run(self,plan,state,receipts,folder,stop,level):
        job = self.active.copy()
        serial = Lock()
        nodes = state["nodes"]
        started = monotonic()
        fatal = ""

        def emit(kind,key,payload):
            with serial:
                state["seq"]+=1
                if key is not None:
                    payload = {**payload, "node_label":plan.steps[key].label}
                event = {**job,"node_id":key,"seq":state["seq"],"time":now(),"type":kind,"payload":payload}
                try:
                    self.store.append(folder,event)
                except OSError as exc:
                    stop.set()
                    problem = describe_error(exc, path=folder/"events.jsonl", action="工作流日志写入失败")
                    if kind!="finished":
                        raise RuntimeError(problem) from exc
                    event["payload"]["status"]="failed"
                    event["payload"]["reason"]="\n".join(dict.fromkeys(filter(None, (
                        payload.get("reason"), problem))))
                if kind=="finished":
                    self.active=None
                try:
                    self.publish(event)
                except Exception:
                    logging.exception("工作流事件发送失败，可从磁盘补读")

        checkpoints = folder/"nodes"
        # 只有结果边会引用私有暂存。saved 边只引用实际提交的文件。
        consumers = {key:set() for key in plan.steps}
        for step in plan.steps.values():
            for group in step.groups:
                for token in group:
                    if ":r:" in token:
                        consumers[token.split(":")[0]].add(step.id)

        def persist():
            with serial:
                self.store.save(state)

        def status(key,value,payload):
            nodes[key] = value
            if "reason" in payload:
                state["reasons"][key]=payload["reason"]
            if "origin" in payload:
                state["origins"][key]=payload["origin"]
            emit("succeeded" if value=="success" else value,key,payload)
            persist()

        def checkpoint(key):
            return checkpoints/(str(artifacts.numbers[key])+".json")

        def release():
            for key,children in list(consumers.items()):
                if nodes[key]=="success" and all(nodes[k]=="success" for k in children):
                    self.store.purge(folder,artifacts.numbers[key])
                    for token in plan.steps[key].results:
                        if token.startswith(key+":r:"):
                            artifacts.records.pop(token,None)
                    del consumers[key]

        def discard_incomplete(key):
            # 覆盖后，下游可能还要读取有损编码前的像素或补交透明副本。
            # 仅保留有已提交主图的此类节点，其余暂存可从输入重新生成。
            step = plan.steps[key]
            if key not in artifacts.needs_checkpoint or not any(
                receipts.get(t["path"],{}).get("node_id")==key for t in step.targets
            ):
                self.store.purge(folder,artifacts.numbers[key])

        def restore():
            artifacts.freeze()
            paths = {p for s in plan.steps.values() if nodes[s.id]!="success" for g in s.groups for p in g
                     if p not in artifacts.replaced_inputs}
            needed = {p.split(":")[0] for p in paths if ":r:" in p or ":s:" in p}
            for key,value in nodes.items():
                if value=="success":
                    entries = read(checkpoint(key)) if key in needed else {}
                    for token,record in entries.items():
                        if token in paths:
                            check_resources(record["versions"])
                            artifacts.records[token]=record
                    emit("reused",key,{"detail":"沿用上次成功结果"})
                else:
                    discard_incomplete(key)

        def schedule():
            active = {}
            models = {k for k,s in plan.steps.items() if s.kind=="upscale" or
                      (s.kind=="transparent_image" and s.options["enable_matting"])}
            with ThreadPoolExecutor(max_workers=state["concurrency"],thread_name_prefix="node") as pool:
                while active or "waiting" in nodes.values():
                    if not active:
                        artifacts.share = _shares(plan,nodes,models,state["concurrency"])
                    # 负载上升时收紧后续派发，不中断在途节点。
                    limit = min(state["concurrency"],worker_limit(plan,level),cpu_limit(level)) if level!="off" else 1
                    for key,step in plan.steps.items():
                        if nodes[key]!="waiting":
                            continue
                        if stop.is_set():
                            status(key,"cancelled",{"reason":"取消后不再派发"})
                            continue
                        failed = next((a for a in step.parents if nodes[a] in ("failed","blocked")),None)
                        if failed:
                            origin = state["origins"].get(failed,failed)
                            status(key,"blocked",{"origin":origin,"reason":plan.steps[origin].label+" 执行失败"})
                        elif len(active)<limit and all(nodes[a]=="success" for a in step.parents):
                            # 整个模型节点独占，避免小批之间反复切换模型。跳过等待者，继续派发 CPU 分支。
                            if key in models and not models.isdisjoint(active.values()):
                                continue
                            status(key,"running",{"detail":step.detail,"source":step.source})
                            active[pool.submit(artifacts.process,step)]=key
                            state["peak"] = max(state["peak"],len(active))
                    if not active:
                        if "waiting" in nodes.values():
                            raise ValueError("未满足执行依赖，请核对工作流")
                        break
                    completed,_ = wait(active,return_when=FIRST_COMPLETED)
                    for future in completed:
                        key = active.pop(future)
                        try:
                            records = future.result()
                            atomic_json(checkpoint(key),records)
                        except Exception as exc:
                            logging.getLogger(__name__).debug("节点失败 run=%s node=%s",job["run_id"],key,exc_info=True)
                            cancelled = stop.is_set() and isinstance(exc,InterruptedError)
                            status(key,"cancelled" if cancelled else "failed",
                                   {"reason":describe_error(exc),"retryable":True,"stage":"execute"})
                            discard_incomplete(key)
                        else:
                            # 一个节点的全部条目都成功后，统一向后续消费者发布。
                            artifacts.records.update(records)
                            status(key,"success",{"detail":plan.steps[key].detail,
                                                  "count":len(plan.steps[key].targets)})
                    release()
        try:
            emit("started",None,{"name":state["name"],"concurrency":state["concurrency"],
                                 "total":len(nodes),"previous":job["attempt"]-1,"batch_acceleration":level})
            artifacts = Artifacts(plan,self.features,self.store.scratch(folder),stop,receipts,emit,level=level)
            restore()
            schedule()
        except Exception as exc:
            if not isinstance(exc,InterruptedError):
                logging.getLogger(__name__).debug("流程中断 run=%s",job["run_id"],exc_info=True)
                fatal=describe_error(exc)
            for key,status_name in nodes.items():
                if status_name in ("running","waiting"):
                    nodes[key]="cancelled"
        finally:
            outcome = ("failed" if fatal or "failed" in nodes.values() else
                       "cancelled" if "cancelled" in nodes.values() else "completed")
            warnings = []
            if outcome=="completed":
                try:
                    self.store.purge(folder)
                except (OSError,ValueError) as exc:
                    logging.exception("工作流临时文件清理失败")
                    warnings.append(describe_error(exc, path=folder/"stage", action="成片已保存，但工作流临时文件清理失败"))
            state.update(time=now(),status=outcome)
            payload = {"status":outcome,"peak":state["peak"],"count":len(receipts),
                       "elapsed_ms":round((monotonic()-started)*1000),"reason":fatal}
            if warnings:
                payload["warnings"] = warnings
            try:
                # 终态投递前持久化，确保事件回调可以立即查询或重试。
                state["seq"]+=1
                persist()
            except OSError as exc:
                problem=describe_error(exc, path=folder, action="工作流状态保存失败")
                payload.update(status="failed",reason="\n".join(filter(None,(fatal,problem))))
            finally:
                state["seq"]-=1
                emit("finished",None,payload)
