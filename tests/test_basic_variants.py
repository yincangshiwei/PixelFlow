"""基础处理一图多规格的清单、逐图修正、恢复与工作流回读。"""
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from core.image_processor import resize_image
from engine.adapters.state import current_version
from engine.domain.workflow import DEFAULTS
from engine.interfaces.service import Engine
from test_engine_features import LocalCase


def variants():
    return {
        "geometry": {"enable_rotate": True, "rotate": 90, "flip_h": True, "enable_crop": True,
                     "crop_mode": "ratio", "enable_resize": True, "resize_mode": "long", "resize_w": 80},
        "sizes": [{"resize_mode": "height", "resize_w": 1200, "resize_h": 24}],
    }


def workflow(first, second=None, port="result"):
    nodes = [dict(id="source", kind="source", x=0, y=0, preset="", params={"selected": True},
                  output=dict(enabled=False, name="选择", path=""))]
    edges = []
    for index, (name, params) in enumerate((("sizes", first), ("next", second)), 1):
        if params is None:
            break
        edges.append({"from": nodes[-1]["id"], "port": "result" if index == 1 else port,
                      "to": name, "input": "images"})
        nodes.append(dict(id=name, kind="basic_process", x=index * 280, y=0, preset="", params=params,
                          output=dict(enabled=True, name=name, path="", options=DEFAULTS.copy())))
    return dict(version=2, name="按勾选范围交付", nodes=nodes, edges=edges)


class BasicVariants(LocalCase):
    def reference(self, index=0):
        return {k: self.entries[index][k] for k in ("entry_id", "source_version")}

    def override(self, index=0):
        return dict(version=self.entries[index]["source_version"], x=10, y=15, w=80, h=120)

    def restart(self):
        self.engine.close()
        self.engine = Engine(self.data, self.receive)
        self.addCleanup(self.engine.close)
        self.done.clear()

    def flow_plan(self, flow, *, error=False, ids=None):
        return self.call("workflow.plan", flow=flow, entry_ids=self.ids, selected_ids=ids or self.ids,
                         desktop=str(self.out / "流程"), concurrency=1, error=error)

    def finish_flow(self, method="workflow.start", *, expected="completed", **args):
        self.done.clear()
        job = self.call(method, **args)
        self.assertTrue(self.done.wait(15), self.events[-3:])
        self.engine.workflows.thread.join(5)
        self.assertEqual(self.events[-1]["payload"]["status"], expected, self.events[-3:])
        return job

    def test_order_numbering_one_source_many_sizes_and_dormant_sizes(self):
        options = dict(variants(), enable_rename=True, prefix="SKU", digits=3, start_index=9)
        options["sizes"].append(dict(resize_mode="fit", resize_w=50, resize_h=60))
        targets = self.plan("basic_process", options, ids=self.ids[::-1])["targets"]
        self.assertEqual([t["order"] for t in targets], list(range(1, 7)))
        self.assertEqual([t["inputs"] for t in targets], [[self.ids[1]]] * 3 + [[self.ids[0]]] * 3)
        self.assertEqual(len({t["entry_id"] for t in targets}), 6)
        self.assertEqual([Path(t["path"]).name for t in targets],
                         [f"SKU_{n:03d}_{end}.png" for n in (9, 10)
                          for end in ("01_long80", "02_height24", "03_fit50x60")])
        self.assertFalse(self.out.exists())
        selected = self.call("output.plan", feature_id="basic_process", schema_version=1,
                             entry_ids=self.ids[1:], options=options, output_names={self.ids[1]: "封面"},
                             policy={"mode": "custom", "root_dir": str(self.out)})
        self.assertEqual([Path(t["path"]).name for t in selected["targets"]],
                         ["封面_01_long80.png", "封面_02_height24.png", "封面_03_fit50x60.png"])
        result = self.run_plan(selected)
        self.assertEqual(result[-1]["payload"]["batch"]["success"], 3)
        self.assertEqual([(e["payload"]["width"], e["payload"]["height"])
                          for e in result if e["type"] == "succeeded"], [(80, 80), (24, 24), (50, 50)])
        options["geometry"]["enable_resize"] = False
        target, = self.plan("basic_process", options, ids=self.ids[:1])["targets"]
        self.assertEqual(target["entry_id"], self.ids[0])
        self.assertEqual(Path(target["path"]).name, "SKU_009.png")

    def test_same_filename_across_directories_existing_files_and_protected_input(self):
        other = self.root / "另一组" / self.files[0].name
        other.parent.mkdir()
        Image.new("RGB", (90, 90), "red").save(other)
        entry, = self.call("import.add", paths=[str(other)])["entries"]
        ids = [self.ids[0], entry["entry_id"]]
        self.out.mkdir()
        taken = self.out / "花 1_01_long80.png"
        taken.write_bytes(b"already present")
        policy = dict(mode="custom", root_dir=str(self.out), auto_subfolder=False, keep_structure=False)
        conflict = self.plan("basic_process", variants(), policy=dict(policy, file_overwrite=True),
                             ids=ids, error=True)
        self.assertIn("冲突", conflict["message"])
        rows = self.success("basic_process", variants(), policy=policy, ids=ids)
        self.assertEqual([Path(row["path"]).name for row in rows],
                         ["花 1_01_long80_1.png", "花 1_02_height24.png",
                          "花 1_01_long80_2.png", "花 1_02_height24_1.png"])
        self.assertEqual(taken.read_bytes(), b"already present")
        for row in rows[2:]:
            with Image.open(row["path"]) as reopened:
                self.assertEqual(reopened.getpixel((1, 1))[:3], (255, 0, 0))
        protected = self.src / taken.name
        protected.write_bytes(other.read_bytes())
        self.call("import.add", paths=[str(protected)])
        problem = self.plan("basic_process", variants(), ids=self.ids[:1], error=True,
                            policy=dict(policy, file_overwrite=True, root_dir=str(self.src)))
        self.assertIn("原图", problem["message"])
        self.assertEqual(protected.read_bytes(), other.read_bytes())

    def test_invalid_sizes_single_edit_and_batch_overwrite_rejected(self):
        size, = variants()["sizes"]
        for sizes in (None, {}, [size] * 8, [dict(size, resize_h=0)], [dict(size, resize_mode="stretch")],
                      [dict(size, no_upscale=False)], [{"resize_mode": "width"}]):
            with self.subTest(sizes=sizes):
                self.plan("basic_process", dict(variants(), sizes=sizes), error=True)
        max_options = dict(variants(), sizes=[size] * 7)
        targets = self.plan("basic_process", max_options, ids=self.ids[:1])["targets"]
        self.assertEqual(len({t["path"] for t in targets}), 8)
        issue = self.plan("basic_process", variants(), policy={"mode": "overwrite"}, error=True)
        self.assertIn("多规格", issue["message"])
        self.call("single.apply", **self.reference(), feature_id="basic_process", options=variants(), error=True)
        self.assertFalse(self.out.exists())

    def test_crop_corrections_reject_stale_unknown_malformed_or_disabled(self):
        box = self.override()
        source = self.ids[0]
        for mapping in (None, [], {"unknown": box}, {self.ids[1]: self.override(1)},
                        {source: dict(box, version="old")}, {source: dict(box, w=0)},
                        {source: dict(box, x=False)}, {source: dict(box, x=-1)},
                        {source: dict(box, x=100000)}, {source: dict(box, label="bad")}):
            with self.subTest(mapping=mapping):
                self.plan("basic_process", dict(variants(), crop_overrides=mapping),
                          ids=self.ids[:1], error=True)
        options = dict(variants(), crop_overrides={source: box})
        self.flow_plan(workflow(options), error=True)
        self.call("preview.request", **self.reference(), feature_id="basic_process", schema_version=1,
                  purpose="draft", revision=1, options=options, viewport={"max_size": 512}, error=True)
        options["geometry"]["enable_crop"] = False
        self.plan("basic_process", options, error=True)
        self.assertFalse(self.out.exists())

    def test_manual_box_overrides_one_source_all_sizes_matches_preview_and_single_edit(self):
        options = variants()
        box = self.override()
        original = self.files[0].read_bytes()
        rows = self.success("basic_process", dict(options, crop_overrides={self.ids[0]: box}))
        self.assertEqual([row["details"]["geometry_box"] for row in rows],
                         [[10, 15, 80, 120]] * 2 + [[0, 55, 100, 100]] * 2)
        self.assertEqual([(row["width"], row["height"]) for row in rows],
                         [(53, 80), (16, 24), (80, 80), (24, 24)])
        with Image.open(self.files[0]) as src:
            manual = src.transpose(Image.Transpose.TRANSPOSE).crop((10, 15, 90, 135))
            for row in rows[:2]:
                with Image.open(row["path"]) as result:
                    expected = resize_image(manual, (row["width"], row["height"]), "stretch")
                    self.assertEqual(result.tobytes(), expected.tobytes())
        manual_params = {"geometry": dict(options["geometry"], crop_mode="manual",
                                          crop_x=10, crop_y=15, crop_w=80, crop_h=120)}
        preview = self.call("preview.request", **self.reference(), feature_id="basic_process", schema_version=1,
                            purpose="draft", revision=1, options=manual_params, viewport={"max_size": 512})
        self.assertEqual(preview["details"]["geometry_size"], [100, 200])
        self.assertEqual(preview["details"]["geometry_box"], [10, 15, 80, 120])
        step = self.call("single.apply", **self.reference(), feature_id="basic_process", options=manual_params)
        single = self.root / "单图.png"
        self.call("single.save", **self.reference(), edit_id=step["edit_id"], target=str(single))
        with Image.open(rows[0]["path"]) as result:
            for path in (single, self.data / "cache" / "previews" / (preview["resource_id"] + ".png")):
                with Image.open(path) as image:
                    self.assertEqual(image.size, result.size)
                    self.assertEqual(image.convert("RGBA").tobytes(), result.tobytes())
        self.assertEqual(original, self.files[0].read_bytes())

    def test_invalid_frame_or_changed_source_fails_only_that_sources_variants(self):
        # 文件在生成清单后被替换时，不得把旧版的手工裁框套在新图上。
        for scenario in ("outside", "changed"):
            with self.subTest(scenario=scenario):
                box = self.override()
                if scenario == "outside":
                    box["x"] = 120
                options = dict(variants(), crop_overrides={self.ids[0]: box})
                plan = self.plan("basic_process", options)
                if scenario == "changed":
                    Image.new("RGB", (90, 160), "green").save(self.files[0])
                original = self.files[0].read_bytes()
                events = self.run_plan(plan, replace_unfinished=True)
                failed = [event for event in events if event["type"] == "failed"]
                self.assertEqual([event["entry_id"] for event in failed],
                                 [t["entry_id"] for t in plan["targets"][:2]])
                self.assertIn("手动裁框" if scenario == "outside" else "内容已变化", failed[0]["payload"]["reason"])
                self.assertEqual([Path(t["path"]).is_file() for t in plan["targets"]],
                                 [False, False, True, True])
                self.assertEqual(self.files[0].read_bytes(), original)

    def test_four_sided_crop_review_warning_survives_compression_and_workflow(self):
        path = self.src / "白底商品.png"
        image = Image.new("RGB", (160, 100), "white")
        image.paste("red", (12, 10, 148, 90))
        image.save(path)
        entry, = self.call("import.add", paths=[str(path)])["entries"]
        self.ids.append(entry["entry_id"])
        selected = self.ids[-1:]
        options = dict(geometry=dict(enable_crop=True, crop_mode="auto"),
                       enable_compress=True, compress_mode="size", target_size_kb=10)
        view = self.call("preview.request", feature_id="basic_process", schema_version=1,
                         entry_id=entry["entry_id"], source_version=entry["source_version"],
                         purpose="draft", revision=1, options=options, viewport={"max_size": 512})
        info = view["details"]
        self.assertIn("请复核裁框", info["warning"])
        self.assertIn(info["warning"], info["warnings"])
        row, = self.success("basic_process", options, ids=selected)
        self.assertEqual((row["width"], row["height"]), (136, 80))
        self.assertIn(info["warning"], row["warnings"])
        plan = self.flow_plan(workflow(options), ids=selected)
        self.finish_flow(plan_id=plan["plan_id"])
        event, = [e for e in self.events if e["type"] == "processed" and e["node_id"] == "sizes"]
        self.assertIn(info["warning"], event["payload"]["warnings"])

    def test_cancel_restart_resume_and_retry_per_variant_keeps_names_and_boxes(self):
        options = dict(variants(), crop_overrides={self.ids[0]: self.override()}, enable_rename=True, prefix="交付")
        plan = self.plan("basic_process", options)
        targets = plan["targets"]
        batches = self.engine.batches
        publish = batches._publish

        def cancel_after_first(event):
            publish(event)
            if event["type"] == "succeeded":
                self.call("batch.cancel", session_id=event["session_id"], job_id=event["job_id"])

        with patch.object(batches, "_parallel", False), patch.object(batches, "_publish", cancel_after_first):
            events = self.run_plan(plan)
        self.assertEqual(events[-1]["payload"]["status"], "cancelled")
        self.assertEqual(events[-1]["payload"]["batch"]["success"], 1)
        first = targets[0]["path"]
        before = current_version(first)
        self.assertTrue(before)
        self.assertFalse(any(Path(t["path"]).exists() for t in targets[1:]))
        job = {k: events[0][k] for k in ("session_id", "job_id")}
        self.restart()
        snapshot = self.call("session.snapshot", **job)
        self.assertEqual(snapshot["targets"], targets)
        self.assertNotIn("crop_overrides", snapshot["options"])
        process = self.engine.features.process

        def fail_one(feature, item, *args, **kwargs):
            if item.order == 3:
                raise OSError("仅这个规格暂时被占用")
            return process(feature, item, *args, **kwargs)

        with patch.object(self.engine.features, "process", fail_one):
            resumed = self.call("batch.resume", mode="resume", **job)
            self.assertTrue(self.done.wait(15))
        self.assertEqual(self.events[-1]["payload"]["batch"]["failed"], 1)
        rows = [e for e in self.events if e["job_id"] == resumed["job_id"] and e["type"] == "succeeded"]
        self.assertEqual([e["entry_id"] for e in rows], [targets[i]["entry_id"] for i in (1, 3)])
        self.assertEqual(rows[0]["payload"]["details"]["geometry_box"], [10, 15, 80, 120])
        self.assertEqual(rows[0]["payload"]["width"], 16)
        self.restart()
        last = self.call("batch.resume", mode="retry", **resumed)
        self.assertTrue(self.done.wait(15))
        self.assertEqual(self.events[-1]["payload"]["batch"]["success"], 4)
        item, = [e for e in self.events if e["job_id"] == last["job_id"] and e["type"] == "succeeded"]
        self.assertEqual(item["payload"]["path"], targets[2]["path"])
        self.assertEqual(current_version(first), before)
        self.assertEqual({str(path) for path in self.out.rglob("*") if path.is_file()},
                         {t["path"] for t in targets})
        # 查阅重启前的同一张原图时，两份成片仍须各自命中原记录。
        first_two = [e for e in self.events if e["type"] == "succeeded" and e["payload"]["order"] <= 2]
        self.assertEqual(len(first_two), 2)
        for event in first_two:
            args = {k: event[k] for k in ("session_id", "job_id", "entry_id")}
            for artifact, size in (("source", (200, 100)),
                                   ("main", (event["payload"]["width"], event["payload"]["height"]))):
                field = "source_version" if artifact == "source" else "output_version"
                result = self.call("result.open", feature_id="basic_process", **args,
                                   artifact=artifact, output_version=event["payload"][field],
                                   viewport={"max_size": 512})
                self.assertEqual((result["width"], result["height"]), size)

    def test_multiple_sizes_with_compression_and_downstream_results(self):
        first = dict(variants(), enable_rename=True, prefix="SKU", start_index=7, enable_format=True,
                     output_format="jpg", enable_compress=True, compress_mode="size", target_size_kb=8,
                     precision={"keep_smaller": True}, enable_dpi=True, dpi=350)
        rows = self.success("basic_process", first)
        second = dict(enable_format=True, output_format="png")
        for port in ("result", "saved"):
            with self.subTest(port=port):
                plan = self.flow_plan(workflow(first, second, port))
                self.assertEqual(len(plan["outputs"]), 8)
                self.finish_flow(plan_id=plan["plan_id"])
                files = list(map(Path, plan["outputs"]))
                for i, (row, path, derived) in enumerate(zip(rows, files[:4], files[4:])):
                    batch = Path(row["path"])
                    if port == "result":
                        self.assertEqual(path.name, batch.name)
                    self.assertEqual(batch.read_bytes(), path.read_bytes())
                    self.assertEqual(row["details"]["bytes"], path.stat().st_size)
                    self.assertLessEqual(path.stat().st_size, 8192)
                    self.assertFalse(row["details"].get("original_encoding"))
                    with Image.open(path) as jpg, Image.open(derived) as png:
                        self.assertEqual(jpg.format, "JPEG")
                        self.assertEqual(png.format, "PNG")
                        self.assertEqual(jpg.size, (80, 80) if i % 2 == 0 else (24, 24))
                        self.assertEqual(jpg.info["dpi"], (350, 350))
                        self.assertEqual(png.size, jpg.size)
                        encoded = jpg.convert("RGB").tobytes()
                        pixels = png.convert("RGB").tobytes()
                        if port == "saved":
                            self.assertEqual(pixels, encoded)
                        else:
                            self.assertNotEqual(pixels, encoded)

    def test_workflow_protects_source_and_upstream_against_one_to_many_overwrite(self):
        originals = [p.read_bytes() for p in self.files]
        for index in (1, 2):
            flow = workflow(variants(), {"enable_dpi": True})
            flow["nodes"][index]["output"]["options"]["mode"] = "overwrite"
            problem = self.flow_plan(flow, error=True)
            self.assertIn("多规格", problem["message"])
        flow = workflow({"enable_dpi": True}, variants(), "saved")
        flow["nodes"][2]["output"]["options"]["routing"] = "replace"
        problem = self.flow_plan(flow, error=True)
        self.assertIn("一一对应", problem["message"])
        self.assertFalse(self.out.exists())
        self.assertEqual([p.read_bytes() for p in self.files], originals)

    def test_workflow_abort_after_first_size_restarts_without_rewriting_it(self):
        options = variants()
        flow = workflow(options, {"enable_format": True, "output_format": "png"})
        plan = self.flow_plan(flow, ids=self.ids[:1])
        self.assertEqual(len(plan["outputs"]), 4)
        publish = self.engine.workflows.publish

        def stop(event):
            publish(event)
            if event["type"] == "committed" and event["node_id"] == "sizes":
                self.call("workflow.cancel", run_id=event["run_id"], attempt=1)

        with patch.object(self.engine.workflows, "publish", stop):
            job = self.finish_flow(plan_id=plan["plan_id"], expected="cancelled")
        first = plan["outputs"][0]
        version = current_version(first)
        self.assertTrue(version)
        self.assertFalse(any(Path(p).exists() for p in plan["outputs"][1:]))
        self.restart()
        self.finish_flow("workflow.retry", **job, execution_key=plan["execution_key"])
        self.assertEqual(current_version(first), version)
        for i, path in enumerate(plan["outputs"]):
            with Image.open(path) as actual:
                self.assertEqual(actual.size, (80, 80) if i % 2 == 0 else (24, 24))
                if i >= 2:
                    with Image.open(plan["outputs"][i - 2]) as upstream:
                        self.assertEqual(actual.tobytes(), upstream.tobytes())
