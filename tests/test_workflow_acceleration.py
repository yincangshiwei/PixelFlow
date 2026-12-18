"""工作流内的自适应派发。用真实文件核对顺序、回执、清理及无损结果边。"""
import json
from copy import deepcopy
from pathlib import Path
from threading import Event
from unittest.mock import patch

from PIL import Image
from pypdf import PdfReader

from core.metadata_utils import read_image_metadata
from core.processors import transparent_processor
from engine.adapters import workflow_artifacts
from engine.adapters.workflow_artifacts import Artifacts
from test_engine_features import LocalCase


class WorkflowAcceleration(LocalCase):
    def setUp(self):
        super().setUp()
        sample = Path(__file__).resolve().parents[1]/"docs/examples/抠图留档与并行压缩.pixelflow.json"
        self.flow = json.loads(sample.read_text(encoding="utf-8-sig"))
        self.source,self.matte,self.document,self.basic = self.flow["nodes"]
        self.source["params"]["path"] = str(self.src)
        self.matte["params"]["enable_matting"] = False
        # 固定资源探测结果，实际负载和物理核数不影响并发断言。
        self.enterContext(patch("engine.adapters.resources.usable_cores",return_value=8))
        self.enterContext(patch("engine.adapters.resources._idle_fraction",return_value=1.))
        self.memory = 4*1024**3
        for module in ("engine.application.workflows","engine.application.image_schedule"):
            self.enterContext(patch(module+".available_bytes",side_effect=lambda: self.memory))

    def basic_only(self):
        self.flow["nodes"] = [self.source,self.basic]
        self.flow["edges"] = self.flow["edges"][-1:]

    def run_flow(self, *, limit=3, expected="completed"):
        plan = self.call("workflow.plan",flow=self.flow,desktop=str(self.out),concurrency=limit)
        self.done.clear()
        job = self.call("workflow.start",plan_id=plan["plan_id"])
        self.assertTrue(self.done.wait(15),self.events[-4:])
        self.engine.workflows.thread.join(5)
        events = [e for e in self.events if e.get("run_id")==job["run_id"]]
        self.assertEqual(events[-1]["payload"]["status"],expected,events[-4:])
        return events,plan["outputs"]

    def test_parallel_stage_releases_published_files_in_order(self):
        self.basic_only()
        second_ready = Event()
        original = Artifacts.stage_item

        def reverse(artifacts,step,index):
            if index==0 and not second_ready.wait(5):
                raise RuntimeError("第二张未独立派发")
            record = original(artifacts,step,index)
            if index==1:
                second_ready.set()
            return record

        observed = []
        store = self.engine.workflows.store
        publish = self.engine.workflows.publish

        def watch(event):
            publish(event)
            if event["type"]=="processed":
                stage = store.folder(event["run_id"])/"stage"
                observed.append(sorted(p.name for p in stage.rglob("*.jpg")))

        with patch.object(Artifacts,"stage_item",reverse), patch.object(self.engine.workflows,"publish",watch):
            events,outputs = self.run_flow(limit=1)
        self.assertEqual(events[-1]["payload"]["peak"],1)  # 一个节点内的两张图片
        self.assertEqual([e["payload"]["path"] for e in events if e["type"]=="committed"],outputs)
        self.assertEqual(observed,[["1.jpg"],[]])
        self.assertFalse((store.folder(events[-1]["run_id"])/"stage").exists())

    def test_disabled_runs_each_branch_and_item_in_order(self):
        self.engine.runtime.settings["batchAcceleration"] = "off"
        events,_ = self.run_flow(limit=8)
        self.assertEqual(events[0]["payload"]["concurrency"],1)
        self.assert_serial(events)

    def model_branches(self):
        self.matte["params"]["enable_matting"] = True
        upscale = self.document
        upscale.update(kind="upscale",params={"engine":"imagesr"})
        self.flow["nodes"] = [self.source,self.matte,upscale]
        self.flow["edges"] = [self.flow["edges"][0],{"from":self.source["id"],"port":"result",
                              "to":upscale["id"],"input":"images"}]
        runtime = self.engine.runtime
        self.enterContext(patch.object(runtime,"require_model"))
        self.enterContext(patch.object(runtime,"require_upscale"))
        self.enterContext(patch.object(runtime,"snapshot",return_value={}))
        self.enterContext(patch("engine.application.image_schedule.prepare_matting_device"))
        self.enterContext(patch.object(transparent_processor,"ensure_matting_session_ready",
                                       return_value={"recommend_batch":2}))
        self.enterContext(patch.object(transparent_processor.TransparentImageProcessor,"matting_many",
                         side_effect=lambda images,*a,**kw: [(im.copy(),{}) for im in images]))
        transform = self.engine.features.transform

        def simulate(feature,image,*args):
            if feature=="upscale":
                return image.copy(),{}
            return transform(feature,image,*args)

        self.enterContext(patch.object(self.engine.features,"transform",side_effect=simulate))
        return self.enterContext(patch.object(workflow_artifacts,"run_ordered",wraps=workflow_artifacts.run_ordered))

    def test_model_branches_run_serially_without_splitting_the_budget(self):
        dispatch = self.model_branches()
        events,outputs = self.run_flow()
        self.assertEqual(events[-1]["payload"]["peak"],1)
        self.assertEqual([e["payload"]["path"] for e in events if e["type"]=="committed"],outputs)
        self.assertEqual([(call.kwargs["feature"],call.kwargs["share"]) for call in dispatch.call_args_list
                          if call.kwargs["feature"]!="path"],[("transparent_image",1),("upscale",1)])

    def test_waiting_model_does_not_block_trim_layout_or_other_cpu_nodes(self):
        layout = deepcopy(self.matte)
        layout["id"] = "layout"
        layout["params"].update(enable_layout=True,canvas_w=150,canvas_h=120)
        dispatch = self.model_branches()
        self.flow["nodes"].extend([layout,self.basic])
        for node in (layout,self.basic):
            self.flow["edges"].append({"from":self.source["id"],"port":"result","to":node["id"],"input":"images"})
        events,outputs = self.run_flow(limit=4)
        self.assertEqual(events[-1]["payload"]["peak"],3)
        self.assertEqual(len(outputs),8)
        seq = {(e["node_id"],e["type"]):e["seq"] for e in events}
        end = seq[self.matte["id"],"succeeded"]
        for node in (layout,self.basic):
            self.assertLess(seq[node["id"],"running"],end)
        self.assertLess(end,seq[self.document["id"],"running"])
        self.assertEqual(next(c.kwargs["share"] for c in dispatch.call_args_list
                              if c.kwargs["options"].get("enable_matting")),3)

    def test_levels_reach_independent_images_and_non_ai_transparency(self):
        self.flow["nodes"] = [self.source,self.matte]
        self.flow["edges"] = self.flow["edges"][:1]
        self.matte["params"].update(enable_layout=True,canvas_w=150,canvas_h=120)
        expected = None
        for level in ("off","standard","high"):
            self.engine.runtime.settings["batchAcceleration"] = level
            with self.subTest(level=level), \
                 patch.object(workflow_artifacts,"run_ordered",wraps=workflow_artifacts.run_ordered) as dispatch, \
                 patch.object(transparent_processor,"ensure_matting_session_ready") as model:
                events,outputs = self.run_flow(limit=1)
                self.assertEqual(events[0]["payload"]["batch_acceleration"],level)
                args = dispatch.call_args.kwargs
                self.assertEqual(args["level"],level)
                self.assertEqual(args["parallel"],level!="off")
                self.assertEqual(args["matting"] is not None,level!="off")
                model.assert_not_called()
                pixels = []
                for name in outputs:
                    with Image.open(name) as image:
                        self.assertEqual(image.size,(150,120))
                        pixels.append(image.tobytes())
                if expected is None:
                    expected = pixels
                self.assertEqual(pixels,expected)

    def test_standard_finishes_batch_trim_before_starting_layout(self):
        self.flow["nodes"] = [self.source,self.matte]
        self.flow["edges"] = self.flow["edges"][:1]
        self.matte["params"].update(enable_trim=True,enable_layout=True,canvas_w=240,canvas_h=240)
        calls = []
        trim = transparent_processor.trim_transparent
        layout = transparent_processor.place_subject_on_canvas

        def trim_then_record(*args,**kwargs):
            result = trim(*args,**kwargs)
            calls.append("trimmed")
            return result

        def record_then_layout(*args,**kwargs):
            calls.append("layout")
            return layout(*args,**kwargs)

        with patch.object(transparent_processor,"trim_transparent",trim_then_record), \
             patch.object(transparent_processor,"place_subject_on_canvas",record_then_layout):
            self.run_flow()
        self.assertEqual(calls,["trimmed","trimmed","layout","layout"])

    def test_runtime_pressure_reduces_new_nodes_and_items(self):
        publish = self.engine.workflows.publish

        def pressure(event):
            publish(event)
            if event["type"]=="succeeded" and event["node_id"]==self.source["id"]:
                self.memory = 400*1024**2

        with patch.object(self.engine.workflows,"publish",pressure):
            events,_ = self.run_flow(limit=3)
        self.assertEqual(events[0]["payload"]["concurrency"],3)
        self.assert_serial(events)

    def assert_serial(self,events):
        self.assertEqual(events[-1]["payload"]["peak"],1)
        for node in (self.matte,self.basic):
            emitted = [(e["type"],e["payload"]["order"]) for e in events
                       if e["node_id"]==node["id"] and e["type"] in ("processing","processed")]
            self.assertEqual(emitted,[("processing",1),("processed",1),("processing",2),("processed",2)])

    def test_mid_node_cancel_does_not_publish_staged_tail_and_can_resume(self):
        self.basic_only()
        real = self.engine.workflows.publish

        def cancel(event):
            real(event)
            if event["type"]=="committed":
                self.call("workflow.cancel",run_id=event["run_id"],attempt=event["attempt"])

        with patch.object(self.engine.workflows,"publish",cancel):
            events,outputs = self.run_flow(expected="cancelled")
        self.assertEqual([Path(p).exists() for p in outputs],[True,False])
        run = events[-1]["run_id"]
        plan = self.engine.workflows.store.plan(run)
        self.done.clear()
        self.engine.runtime.settings["batchAcceleration"] = "off"
        self.call("workflow.retry",run_id=run,attempt=1,execution_key=plan.describe()["execution_key"])
        self.assertTrue(self.done.wait(15))
        self.engine.workflows.thread.join(5)
        self.assertEqual(self.events[-1]["payload"]["status"],"completed",self.events[-4:])
        self.assertEqual([e["payload"]["path"] for e in self.events if e["type"]=="committed"],outputs)

    def test_parallel_overlay_and_metadata_use_correct_image_and_name(self):
        logo = self.root/"图层.png"
        Image.new("RGBA",(8,8),"navy").save(logo)
        self.matte.update(kind="image_overlay",params={"elements":[
            {"type":"image","asset":str(logo),"width":8,"height":8,"margin":0,"anchor":"bottom_right"}]})
        self.basic.update(kind="metadata_edit",params={"enable_convert":False,"fields":{
            "description":{"enabled":True,"source":"filename"}}})
        self.flow["nodes"] = [self.source,self.matte,self.basic]
        self.flow["edges"] = [self.flow["edges"][0],{"from":self.matte["id"],"port":"result",
                              "to":self.basic["id"],"input":"images"}]
        events,outputs = self.run_flow()
        self.assertEqual([e["payload"]["path"] for e in events if e["type"]=="committed"],outputs)
        for i,path in enumerate(outputs[2:]):
            self.assertEqual(read_image_metadata(path)["description"],self.files[i].stem)
            with Image.open(path) as image:
                self.assertEqual(image.size,(200+i*10,100))
                self.assertEqual(image.getpixel((image.width-1,99)),(0,0,128,255))

    def test_document_group_remains_a_single_ordered_unit(self):
        self.flow["nodes"] = [self.source,self.document]
        self.flow["edges"] = [{"from":self.source["id"],"port":"result",
                               "to":self.document["id"],"input":"images"}]
        self.document["params"].update(group_by_folder=True,count_per_page=1)
        folder = self.src/"第二组"
        folder.mkdir()
        Image.new("RGB",(21,29),"blue").save(folder/"1.png")
        events,outputs = self.run_flow()
        self.assertEqual([e["payload"]["count"] for e in events if e["type"]=="committed"],[2,1])
        self.assertEqual([len(PdfReader(p).pages) for p in outputs],[2,1])

    def test_matting_batch_keeps_alpha_for_copy_and_downstream_before_jpeg(self):
        self.flow["nodes"] = [self.source,self.matte,self.basic]
        self.flow["edges"] = [self.flow["edges"][0],{"from":self.matte["id"],"port":"result",
                               "to":self.basic["id"],"input":"images"}]
        self.matte["params"].update(enable_matting=True,matting_model="ben3",enable_trim=False,
                                    output_format="jpg",jpg_background="#eeeeee")
        self.matte["output"]["options"]["matting"] = True
        self.basic["params"].update(enable_compress=False,output_format="png")
        self.enterContext(patch.object(self.engine.runtime,"require_model"))
        self.enterContext(patch.object(self.engine.runtime,"snapshot",return_value={}))
        self.enterContext(patch.object(transparent_processor,"ensure_matting_session_ready",
                                       return_value={"recommend_batch":2,"device":"cuda"}))

        def predict(images,*,batch_sizes,**kwargs):
            batch_sizes[:] = [len(images)]*len(images)
            return [im.copy() for im in images]

        with patch.object(transparent_processor,"remove_background_batch",side_effect=predict) as batch, \
             patch.object(transparent_processor,"remove_background",side_effect=AssertionError("意外单图推理")):
            events,outputs = self.run_flow(limit=1)
        batch.assert_called_once()
        self.assertEqual([e["payload"].get("matting_batch") for e in events
                          if e["type"]=="processed" and e["node_id"]==self.matte["id"]],[2,2])
        self.assertEqual([e["payload"]["path"] for e in events if e["type"]=="committed"],outputs)
        for i,src in enumerate(self.files):
            with Image.open(src) as original, Image.open(outputs[2*i]) as jpeg, \
                    Image.open(outputs[2*i+1]) as copy, Image.open(outputs[4+i]) as child:
                self.assertEqual(jpeg.format,"JPEG")
                self.assertEqual(copy.tobytes(),original.tobytes())
                self.assertEqual(child.tobytes(),original.tobytes())
