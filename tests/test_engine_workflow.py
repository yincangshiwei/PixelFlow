"""正式执行器行为。直接加载交付示例，离线用已有 Alpha 的图片替代推理。"""
import json
import os
from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader

from engine.adapters.state import current_version
from engine.adapters.workflow_artifacts import Artifacts
from engine.adapters.transparent import load_source
from engine.application.workflows import worker_limit
from engine.interfaces.service import Engine
from test_engine_features import LocalCase

ROOT = Path(__file__).resolve().parents[1]


class WorkflowTests(LocalCase):
    def example(self,parallel=True):
        path = ROOT/"docs/examples"/("抠图留档与并行压缩.pixelflow.json" if parallel else "抠图与排版.pixelflow.json")
        flow = json.loads(path.read_text(encoding="utf-8-sig"))
        for n in flow["nodes"]:
            if n["kind"]=="path":
                n["params"]["path"]=str(self.src if parallel else self.out)
            elif n["kind"]=="transparent_image":
                n["params"]["enable_matting"]=False
        return flow

    def plan_flow(self,flow,limit=3,error=False,**params):
        return self.call("workflow.plan",flow=flow,entry_ids=self.ids,desktop=str(self.out),
                         concurrency=limit,error=error,**params)

    def finish(self,job,expected="completed"):
        self.assertTrue(self.done.wait(20),self.events[-3:])
        self.done.clear()
        self.engine.workflows.thread.join(5)
        self.assertFalse(self.engine.workflows.busy)
        events = [e for e in self.events if e.get("attempt")==job["attempt"] and e["run_id"]==job["run_id"]]
        self.assertEqual(events[-1]["type"],"finished")
        self.assertEqual(events[-1]["payload"]["status"],expected,[e for e in events if e["type"] in ("failed","finished")])
        self.assertEqual(sum(e["type"]=="finished" for e in events),1)
        return events

    def test_read_only_destination_reports_node_during_planning(self):
        with patch("engine.adapters.output_files._can_create", return_value=False):
            problem = self.plan_flow(self.example(), error=True)
        self.assertIn("目录无写入权限", problem["message"])
        self.assertIn("透明图处理", problem["message"])
        self.assertFalse(self.out.exists())

    def test_agent_plan_isolated_sources_order_and_desktop_plan(self):
        desktop = self.plan_flow(self.example())
        snapshot = self.engine.materials.collection_id
        other = self.root/"其他"/self.files[0].name
        other.parent.mkdir()
        other.write_bytes(self.files[1].read_bytes())
        flow = self.example(False)
        flow["nodes"][0]["params"]["selected"] = True
        result = self.call("workflow.agentPlan", flow=flow, output_dir=str(self.out),
                           inputs=[str(other),str(self.files[0]),str(self.root/"缺失.png")])
        self.assertEqual(result["input_count"],2)
        self.assertEqual(len(result["skipped"]),1)
        self.assertFalse(self.out.exists())
        job = self.call("workflow.agentStart",plan_id=result["plan_id"])
        events = self.finish(job)
        self.assertEqual([e["payload"]["path"] for e in events if e["type"]=="committed"],result["outputs"])
        self.assertEqual([v["path"] for v in self.engine.workflows.store.plan(job["run_id"]).sources.values()],
                         [str(other), str(self.files[0])])
        self.assertEqual(snapshot,self.engine.materials.collection_id)
        self.assertEqual(desktop["plan_id"],self.engine.workflows.prepared.plan_id)
        self.call("workflow.agentStart",plan_id=result["plan_id"],error=True)

    def test_agent_disallows_overwrite_outside_and_expired_plans(self):
        flow = self.example()
        args = dict(flow=flow,output_dir=str(self.out))
        flow["nodes"][1]["output"]["options"]["replace"]=True
        self.call("workflow.agentPlan",**args,error=True)
        self.call("workflow.agentPlan",flow=self.example(False),inputs=[str(self.files[0])],
                  output_dir=str(self.out/"指定子目录"),error=True)
        args["flow"] = self.example()
        plan = self.call("workflow.agentPlan", **args)
        with patch("engine.application.workflows.monotonic",return_value=float("inf")):
            self.call("workflow.agentStart",plan_id=plan["plan_id"],error=True)
        self.assertFalse(self.out.exists())
        plans = [self.call("workflow.agentPlan",**args)["plan_id"] for _ in range(5)]
        self.call("workflow.agentStart",plan_id=plans[0],error=True)
        self.assertEqual(len(self.engine.workflows.agent_plans),4)
        self.assertFalse(self.out.exists())

    def test_workflow_event_failure_reports_stage_and_does_not_lose_final_state(self):
        plan = self.plan_flow(self.example())
        store = self.engine.workflows.store
        with patch.object(store, "append", side_effect=PermissionError(13, "Permission denied")):
            job = self.call("workflow.start", plan_id=plan["plan_id"])
            events = self.finish(job, expected="failed")
        reason = events[-1]["payload"]["reason"]
        for part in ("工作流日志写入失败","读写权限","events.jsonl","Errno 13"):
            self.assertIn(part, reason)
        self.assertEqual(reason.count("工作流日志写入失败"),1)

    def test_workflow_cleanup_error_warns_without_losing_outputs(self):
        plan = self.plan_flow(self.example(False))
        store = self.engine.workflows.store
        purge = store.purge
        def deny_final(folder, number=None):
            if number is None:
                raise PermissionError(13, "Permission denied")
            purge(folder,number)
        with self.assertLogs(level="ERROR"), patch.object(store, "purge", side_effect=deny_final):
            job = self.call("workflow.start", plan_id=plan["plan_id"])
            events = self.finish(job)
        self.assertTrue(Path(plan["outputs"][0]).is_file())
        self.assertIn("成片已保存",events[-1]["payload"]["warnings"][0])
        warning, = self.call("history.query", area="workflow", batch=job["run_id"],
                             level="warn",term="临时文件清理失败")["rows"]
        self.assertIn("读写权限",warning["text"])

    def test_both_examples_real_outputs_and_replay(self):
        for i in range(3,9):
            Image.new("RGBA",(96,85),(15,3,i*20,113)).save(self.src/f"花 {i}.png")
        self.ids += [e["entry_id"] for e in self.call("import.add",paths=[str(self.src)])["entries"]]
        for parallel in (False,True):
            with self.subTest(parallel=parallel):
                old = self.out/"#2 透明图处理"/"上次.png"
                if parallel:
                    old.parent.mkdir(parents=True,exist_ok=True)
                    old.write_bytes(self.files[0].read_bytes())
                plan = self.plan_flow(self.example(parallel),limit=1)
                job = self.call("workflow.start",plan_id=plan["plan_id"])
                events = self.finish(job)
                self.assertEqual(events[-1]["payload"]["peak"],1)
                self.assertEqual(len(plan["outputs"]),17 if parallel else 1)
                committed = {e["payload"]["path"]:e["payload"] for e in events if e["type"]=="committed"}
                self.assertEqual(set(committed),set(plan["outputs"]))
                for name,receipt in committed.items():
                    self.assertEqual(current_version(name),receipt["version"])
                pdf, = [p for p in plan["outputs"] if p.endswith(".pdf")]
                self.assertEqual(len(PdfReader(pdf).pages),2)
                self.assertEqual(committed[pdf]["pages"],2)
                view = self.call("workflow.open",run_id=job["run_id"],path=pdf,output_version=current_version(pdf),
                                 viewport={"max_size":180},revision=1,page=1)
                self.assertEqual(view["pixel_height"],180)
                self.assertEqual(events,self.call("workflow.replay",run_id=job["run_id"])["events"])
                self.assertTrue(self.call("workflow.replay",run_id=job["run_id"],limit=3)["more"])
                if parallel:
                    self.assertEqual(old.read_bytes(),self.files[0].read_bytes())
                    self.assertIn("本批已保存目录",plan["steps"][-1]["source"])
                    self.assertEqual(sum(p.endswith(".jpg") for p in committed),8)
                    self.assertEqual(sum(p.endswith(".png") for p in committed),8)
                self.assertFalse((self.data/"workflows"/"runs"/job["run_id"]/"stage").exists())

    def test_failure_only_blocks_descendants_and_restart_retries_without_rewriting(self):
        flow = self.example()
        plan = self.plan_flow(flow)
        real = Artifacts._save_transparent
        img,doc,basic = [n["id"] for n in flow["nodes"][1:]]
        def fail(self,target,output,info,options):
            if target.entry_id==img+":r:1":
                raise OSError("磁盘写入故障")
            return real(self,target,output,info,options)
        with patch.object(Artifacts,"_save_transparent",fail):
            first = self.call("workflow.start",plan_id=plan["plan_id"])
            events = self.finish(first,"failed")
        self.assertEqual([e["payload"]["origin"] for e in events if e["type"]=="blocked"],[img])
        saved = {e["payload"]["path"]:e["payload"]["version"] for e in events if e["type"]=="committed"}
        self.assertEqual(len(saved),3)
        self.engine.close()
        self.engine = Engine(self.data,self.receive)
        self.addCleanup(self.engine.close)
        state = self.call("workflow.snapshot",run_id=first["run_id"])["state"]
        self.assertEqual(state["nodes"][doc],"blocked")
        self.assertEqual(state["nodes"][basic],"success")
        self.call("workflow.retry",**first,execution_key="invalid",error=True)
        job = self.call("workflow.retry",**first,execution_key=plan["execution_key"])
        recovered = self.finish(job)
        self.assertNotIn(basic,[e["node_id"] for e in recovered if e["type"]=="running"])
        self.assertEqual(recovered[0]["seq"],events[-1]["seq"]+1)
        for path,version in saved.items():
            self.assertEqual(current_version(path),version)
        self.assertTrue(all(Path(name).exists() for name in plan["outputs"]))
        self.call("workflow.retry",**first,execution_key=plan["execution_key"],error=True)

    def test_cancel_then_retry_and_changed_source(self):
        start = Event()
        def slow(path):
            start.set()
            if not self.engine.workflows.stop.wait(10):
                raise TimeoutError("未收到取消指令")
            return load_source(path)
        plan = self.plan_flow(self.example(),2)
        with patch("engine.adapters.workflow_artifacts.load_source",slow):
            job = self.call("workflow.start",plan_id=plan["plan_id"])
            self.assertTrue(start.wait(10))
            self.call("workflow.cancel",**job)
            events = self.finish(job,"cancelled")
        self.assertLessEqual(events[-1]["payload"]["peak"],2)
        self.assertFalse(any(Path(p).exists() for p in plan["outputs"]))
        self.assertFalse(list(self.root.rglob(".pixelflow-*")))
        self.files[0].write_bytes(b"changed")
        self.call("workflow.retry",**job,execution_key=plan["execution_key"],error=True)

    def overwrite_plan(self):
        flow = self.example()
        step = flow["nodes"][1]
        step["output"]["options"]["mode"]="overwrite"
        step["params"].update(enable_layout=True,canvas_w=94,canvas_h=94)
        flow["nodes"][2]["output"]["options"]["routing"]="local"
        return self.plan_flow(flow,1)

    def test_overwrite_protects_other_branch_and_requires_confirmation(self):
        plan = self.overwrite_plan()
        self.assertEqual(len(plan["overwrites"]),2)
        self.call("workflow.start",plan_id=plan["plan_id"],error=True)
        self.finish(self.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True))
        for path in self.files:
            with Image.open(path) as im:
                self.assertEqual(im.size,(94,94))
        jpgs=[p for p in plan["outputs"] if p.endswith(".jpg")]
        with Image.open(jpgs[0]) as im:
            self.assertEqual(im.size,(200,100))

    def test_retry_checks_original_bytes_after_overwrite_and_restart(self):
        plan = self.overwrite_plan()
        original = self.files[0].read_bytes()
        real = Artifacts.stage_item
        def fail_branch(artifacts,step,index):
            if step.kind=="basic_process":
                raise OSError("压缩分支写出故障")
            return real(artifacts,step,index)
        with patch.object(Artifacts,"stage_item",fail_branch):
            job = self.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True)
            self.finish(job,"failed")
        versions = [current_version(p) for p in self.files]
        self.assertNotEqual(original,self.files[0].read_bytes())
        stage = self.engine.workflows.store.folder(job["run_id"])/"stage"
        copy = stage/"originals/0.png"
        self.assertEqual(copy.read_bytes(),original)
        self.engine.close()
        self.engine = Engine(self.data,self.receive)
        self.addCleanup(self.engine.close)
        def retry(job):
            return self.call("workflow.retry",**job,execution_key=plan["execution_key"],confirm_overwrite=True)

        # 替换一个字节再还原修改时间，文件标识、大小和时间戳都未变。
        stamp = copy.stat()
        before = current_version(copy)
        copy.write_bytes(original[:-1]+bytes([original[-1]^1]))
        os.utime(copy,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
        self.assertEqual(current_version(copy),before)
        job = retry(job)
        stopped = self.finish(job,"failed")
        self.assertIn("快照",stopped[-1]["payload"]["reason"])
        self.assertFalse(any(e["type"] in ("running","committed") for e in stopped))

        # 已覆盖的文件不能冒充原图，缺失副本或缺少校验记录时均须停止。
        copy.unlink()
        job = retry(job)
        self.assertIn("快照",self.finish(job,"failed")[-1]["payload"]["reason"])
        copy.write_bytes(original)
        manifest = stage/"originals.json"
        saved = manifest.read_bytes()
        manifest.unlink()
        job = retry(job)
        self.assertIn("快照",self.finish(job,"failed")[-1]["payload"]["reason"])
        manifest.write_bytes(saved)
        self.finish(retry(job))
        self.assertEqual([current_version(p) for p in self.files],versions)
        with Image.open(next(p for p in plan["outputs"] if p.endswith(".jpg"))) as im:
            self.assertEqual(im.size,(200,100))
        self.assertFalse(stage.exists())

    def test_failed_snapshot_publish_cleans_pending_and_rebuilds_unsigned_copy(self):
        plan = self.overwrite_plan()
        real = Path.replace
        def fail_second(path,target):
            if path.name=="1.pending":
                raise OSError("模拟快照发布失败")
            return real(path,target)
        with patch.object(Path,"replace",fail_second):
            job = self.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True)
            events = self.finish(job,"failed")
        self.assertIn("模拟快照发布失败",events[-1]["payload"]["reason"])
        stage = self.engine.workflows.store.folder(job["run_id"])/"stage"
        self.assertFalse(list(stage.rglob("*.pending")))
        self.assertFalse((stage/"originals.json").exists())
        # 没有提交过覆盖，允许从仍然匹配的原图重建未校验的旧副本。
        (stage/"originals/0.png").write_bytes(b"bad")
        self.finish(self.call("workflow.retry",**job,execution_key=plan["execution_key"],confirm_overwrite=True))

    def test_cancel_while_copying_cleans_pending_before_terminal_event(self):
        plan = self.overwrite_plan()
        started,release = Event(),Event()
        real = Path.open
        def wait_for_cancel(path,*args,**kwargs):
            stream = real(path,*args,**kwargs)
            if path.suffix==".pending":
                started.set()
                release.wait(5)
            return stream
        versions = [current_version(p) for p in self.files]
        with patch.object(Path,"open",wait_for_cancel):
            job = self.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True)
            try:
                self.assertTrue(started.wait(5))
                self.call("workflow.cancel",**job)
            finally:
                release.set()
            self.finish(job,"cancelled")
        stage = self.engine.workflows.store.folder(job["run_id"])/"stage"
        self.assertFalse(list(stage.rglob("*.pending")))
        self.assertFalse(list(stage.rglob("*.png")))
        self.assertEqual([current_version(p) for p in self.files],versions)
        self.finish(self.call("workflow.retry",**job,execution_key=plan["execution_key"],confirm_overwrite=True))

    def test_only_direct_unbranched_matching_saved_inputs_can_replace(self):
        flow = self.example()
        folder,processed,doc,basic = flow["nodes"]
        flow["nodes"].remove(doc)
        flow["edges"]=[flow["edges"][0],{"from":processed["id"],"to":basic["id"],"input":"images","port":"saved"}]
        basic["output"]["options"]["routing"]="replace"
        self.assertIn("同格式",self.plan_flow(flow,error=True)["message"])
        basic["params"].update(enable_compress=False,output_format="png")
        plan = self.plan_flow(flow)
        self.assertEqual(len(plan["outputs"]),2)
        events=self.finish(self.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True))
        self.assertEqual(sum(e["type"]=="committed" for e in events),4)
        doc["id"]="extra"
        flow["nodes"].append(doc)
        flow["edges"].append({"from":processed["id"],"to":"extra","input":"images","port":"result"})
        self.assertIn("多个分支",self.plan_flow(flow,error=True)["message"])

    def test_current_materials_accepts_all_or_partial_selection_without_repeating_ids(self):
        flow = self.example(False)
        flow["nodes"][0]["params"]["selected"] = True
        version = self.call("import.add", paths=[str(self.files[0])])["collection"]["id"]
        args = dict(flow=flow, desktop=str(self.out), concurrency=1, all_entries=version)
        whole = self.call("workflow.plan", **args, selected_all=True)
        self.assertEqual(whole["steps"][0]["detail"], "2 张图片")
        partial = self.call("workflow.plan", **args, selected_ids=self.ids[:1])
        self.assertEqual(partial["steps"][0]["detail"], "1 张图片")
        self.call("workflow.plan", **args, selected_all=True, selected_ids=self.ids[:1], error=True)
        self.call("workflow.start", plan_id=partial["plan_id"], error=True)

    def test_v1_current_selected_only_and_legacy_output(self):
        flow = self.example(False)
        flow["version"]=1
        flow["nodes"][0]["params"]["selected"]=True
        for n in flow["nodes"]:
            n.pop("output")
        for edge in flow["edges"]:
            edge.pop("port")
        plan = self.plan_flow(flow,selected_ids=[self.ids[1]])
        self.assertEqual(plan["outputs"],[str(self.out/"相机系列.pdf")])
        self.assertEqual(plan["steps"][0]["detail"],"1 张图片")
        self.finish(self.call("workflow.start",plan_id=plan["plan_id"]))
        self.assertEqual(flow["version"],1)

    def test_invalid_edges_cross_branch_collisions_and_unreadable_input(self):
        flow = self.example()
        for limit in (0,5,12):
            self.plan_flow(flow,limit,error=True)
        bad = deepcopy(flow)
        bad["edges"].append(bad["edges"][0])
        self.plan_flow(bad,error=True)
        bad = deepcopy(flow)
        bad["edges"][0]["from"]=bad["nodes"][2]["id"]
        self.plan_flow(bad,error=True)
        bad = deepcopy(flow)
        bad["nodes"][1]["output"]["name"]="../other"
        self.plan_flow(bad,error=True)
        for i in (1,3):
            flow["nodes"][i]["output"]["options"].update(sub=False,replace=True)
            flow["nodes"][i]["output"]["name"]="冲突"
        flow["nodes"][3]["params"].update(output_format="png",enable_compress=False)
        self.assertIn("冲突",self.plan_flow(flow,error=True)["message"])
        (self.src/"损坏.png").write_bytes(b"bad")
        self.assertIn("损坏",self.plan_flow(self.example(),error=True)["message"])

    def basic_flow(self):
        flow = self.example()
        flow["nodes"] = [flow["nodes"][0],flow["nodes"][-1]]
        flow["edges"] = flow["edges"][-1:]
        return flow

    def partial_replacement(self, downstream=False):
        flow = self.basic_flow()
        upstream = flow["nodes"][-1]
        replacing = deepcopy(upstream)
        replacing["id"] = "replace"
        replacing["output"]["options"]["routing"] = "replace"
        replacing["params"].update(quality=35,enable_rename=True,prefix="not-used")
        flow["nodes"].append(replacing)
        flow["edges"].append({"from":upstream["id"],"to":"replace","input":"images","port":"saved"})
        if downstream:
            child = deepcopy(upstream)
            child["id"] = "child"
            child["params"].update(output_format="png",enable_compress=False)
            flow["nodes"].append(child)
            flow["edges"].append({"from":"replace","to":"child","input":"images","port":"result"})
        plan = self.plan_flow(flow)
        publish = self.engine.workflows.publish
        def cancel(event):
            publish(event)
            if event["type"]=="committed" and event["node_id"]=="replace":
                self.call("workflow.cancel",run_id=event["run_id"],attempt=1)
        with patch.object(self.engine.workflows,"publish",cancel):
            job = self.call("workflow.start",plan_id=plan["plan_id"],confirm_overwrite=True)
            events = self.finish(job,"cancelled")
        self.assertEqual(sum(e["type"]=="committed" for e in events),3)
        self.assertEqual([Path(p).name for p in plan["outputs"][:2]],["预览_001.jpg","预览_002.jpg"])
        return plan,dict(**job,execution_key=plan["execution_key"],confirm_overwrite=True)

    def test_resume_saved_replacement_after_cancel_only_processes_remaining_image(self):
        plan,args = self.partial_replacement()
        first,second = plan["outputs"]
        before = current_version(first)
        self.engine.close()
        self.engine = Engine(self.data,self.receive)
        self.addCleanup(self.engine.close)
        events = self.finish(self.call("workflow.retry",**args))
        self.assertEqual([e["payload"]["path"] for e in events if e["type"]=="committed"],[second])
        self.assertEqual(current_version(first),before)
        self.assertFalse((self.engine.workflows.store.folder(args["run_id"])/"stage").exists())

    def test_resume_saved_replacement_retains_lossless_pixels_for_result_edge(self):
        plan,args = self.partial_replacement(downstream=True)
        stage = self.engine.workflows.store.folder(args["run_id"])/"stage"
        pixels, = stage.rglob("0-rgba.png")
        with Image.open(pixels) as image:
            expected = image.convert("RGBA").tobytes()
        self.finish(self.call("workflow.retry",**args))
        with Image.open(plan["outputs"][2]) as child:
            self.assertEqual(child.convert("RGBA").tobytes(),expected)
        self.assertFalse(stage.exists())

    def test_resume_saved_replacement_rejects_external_change(self):
        plan,args = self.partial_replacement()
        first = Path(plan["outputs"][0])
        first.write_bytes(b"external")
        issue = self.call("workflow.retry",**args,error=True)
        self.assertIn("已变化",issue["message"])
        self.assertEqual(first.read_bytes(),b"external")

    def test_resume_saved_replacement_rejects_modified_intermediate_pixels(self):
        _,args = self.partial_replacement(downstream=True)
        stage = self.engine.workflows.store.folder(args["run_id"])/"stage"
        pixels, = stage.rglob("0-rgba.png")
        pixels.write_bytes(b"external")
        events = self.finish(self.call("workflow.retry",**args),"failed")
        self.assertTrue(any("已变化" in e["payload"]["reason"] for e in events if e["type"]=="failed"))
        self.assertFalse(any(e["type"]=="committed" for e in events))

    def test_terminal_step_releases_each_staged_image_after_commit(self):
        self.engine.runtime.settings["batchAcceleration"] = "off"
        plan = self.plan_flow(self.basic_flow())
        publish = self.engine.workflows.publish
        staged = []
        def capture(event):
            publish(event)
            if event["type"]=="processed":
                stage = self.engine.workflows.store.folder(event["run_id"])/"stage"
                staged.append(list(stage.rglob("*.jpg")))
        with patch.object(self.engine.workflows,"publish",capture):
            self.finish(self.call("workflow.start",plan_id=plan["plan_id"]))
        self.assertEqual(staged,[[],[]])
        self.assertTrue(all(Path(name).is_file() for name in plan["outputs"]))

    def test_batch_names_follow_single_mode_and_validate_only_the_active_name(self):
        flow = self.basic_flow()
        basic = flow["nodes"][-1]
        basic["params"].update(enable_rename=True,prefix="SKU",digits=4,start_index=27)
        basic["output"]["name"] = ""
        single = self.plan("basic_process",basic["params"])
        plan = self.plan_flow(flow)
        self.assertEqual([Path(p).name for p in plan["outputs"]],[Path(t["path"]).name for t in single["targets"]])
        self.finish(self.call("workflow.start",plan_id=plan["plan_id"]))
        self.assertTrue(all(Path(p).is_file() for p in plan["outputs"]))
        basic["params"].update(prefix="../invalid")
        self.assertIn("名称",self.plan_flow(flow,error=True)["message"])
        basic["params"].update(prefix_mode="keep")
        self.assertEqual([Path(p).name for p in self.plan_flow(flow)["outputs"]],["花 1_0027.jpg","花 2_0028.jpg"])
        basic["params"].update(enable_rename=False)
        self.assertIn("名称",self.plan_flow(flow,error=True)["message"])
        basic["output"]["name"] = "旧命名"
        self.assertEqual([Path(p).name for p in self.plan_flow(flow)["outputs"]],["旧命名_001.jpg","旧命名_002.jpg"])

    def test_planning_reuses_only_checked_content_and_start_can_update_display_name(self):
        flow = self.basic_flow()
        with patch("engine.application.workflow_plan.load_source",wraps=load_source) as decoder:
            initial = self.plan_flow(flow)
            flow["nodes"][-1]["params"]["quality"] = 69
            plan = self.plan_flow(flow)
            self.assertNotEqual(initial["plan_id"],plan["plan_id"])
            self.assertEqual(decoder.call_count,2)
            self.call("workflow.start",plan_id=plan["plan_id"],name=" ",error=True)
            job = self.call("workflow.start",plan_id=plan["plan_id"],name="新名称")
            self.finish(job)
            data = self.call("workflow.snapshot",run_id=job["run_id"])
            self.assertEqual(data["state"]["name"],"新名称")
            self.assertEqual(data["flow"]["name"],"新名称")
            self.assertEqual(data["plan"]["execution_key"],plan["execution_key"])
            newer = self.plan_flow(flow)
            self.assertNotEqual(plan["outputs"],newer["outputs"])
            self.assertEqual(decoder.call_count,2)
            source = self.files[0]
            before = current_version(source)
            stamp = source.stat()
            source.write_bytes(b"x"*stamp.st_size)
            os.utime(source,ns=(stamp.st_atime_ns,stamp.st_mtime_ns))
            self.assertEqual(current_version(source),before)
            events = self.finish(self.call("workflow.start",plan_id=newer["plan_id"]),"failed")
            self.assertIn("已变更",events[-1]["payload"]["reason"])
            self.assertIn("无法解码",self.plan_flow(flow,error=True)["message"])
            self.assertEqual(decoder.call_count,3)

    def test_current_material_version_requires_explicit_refresh(self):
        flow = self.example(False)
        Image.new("RGB",(201,101),"orange").save(self.files[0])
        self.assertIn("刷新原图",self.plan_flow(flow,error=True)["message"])
        self.call("import.refresh",entry_ids=[self.ids[0]])
        self.assertTrue(self.plan_flow(flow)["outputs"])

    def test_replay_pages_read_each_event_once_and_handle_switch_and_truncation(self):
        store = self.engine.workflows.store
        run = "a"*32
        folder = store.folder(run)
        folder.mkdir(parents=True)
        log = folder/"events.jsonl"
        log.write_bytes(b"".join((json.dumps({"seq":i})+"\n").encode() for i in range(1,32))+b"{")
        found = []
        with patch("engine.adapters.workflow_store.json.loads",wraps=json.loads) as loads:
            while True:
                page = store.replay(run,after_seq=len(found),limit=5)
                found.extend(e["seq"] for e in page["events"])
                if not page["more"]:
                    break
            self.assertEqual(found,list(range(1,32)))
            self.assertEqual(loads.call_count,31)
        self.assertEqual(store.replay(run,after_seq=3,limit=1)["events"],[{"seq":4}])
        log.write_text('{"seq":5}\n',encoding="utf-8")
        self.assertEqual(store.replay(run,after_seq=4)["events"],[{"seq":5}])

    def test_limit_accounts_for_upscaled_pixels_after_layout(self):
        flow = self.example()
        source,layout,_,basic = flow["nodes"]
        layout["params"].update(enable_layout=True,canvas_w=1600,canvas_h=1200)
        basic.update(kind="upscale",params={"engine":"imagesr","engines":{"imagesr":{"factor":"4"}}})
        flow["nodes"] = [source,layout,basic]
        flow["edges"] = [flow["edges"][0],{"from":layout["id"],"to":basic["id"],"port":"saved","input":"images"}]
        runtime = self.engine.features.runtime
        with patch.object(runtime,"require_upscale"),patch.object(runtime,"snapshot",return_value={}):
            self.plan_flow(flow,limit=8)
        plan = self.engine.workflows.prepared
        self.assertEqual(plan.max_pixels,6400*4800)
        with patch("engine.application.workflows.available_bytes",return_value=4*1024**3):
            self.assertEqual(worker_limit(plan),2)
