"""正式引擎必须从原始文件执行，核对真实容器、像素和元数据。"""
import json
import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import patch
from uuid import uuid4

from PIL import Image, PngImagePlugin
from openpyxl import Workbook

from core.metadata_utils import read_image_metadata
from engine.interfaces.service import Engine


class LocalCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.data = self.root / "data"
        self.out = self.root / "成品"
        self.src = self.root / "照片"
        self.src.mkdir()
        self.files = [self.src / f"花 {i}.png" for i in (1, 2)]
        for i, path in enumerate(self.files):
            info = PngImagePlugin.PngInfo()
            info.add_text("Title", "旧标题")
            info.add_text("Author", "保留作者")
            with Image.new("RGBA", (200+i*10, 100), (64, 17, 89, 0)) as im:
                im.paste((200, 80, 20, 255), (25, 10, 175, 90))
                im.save(path, pnginfo=info)
        self.events = []
        self.done = Event()
        self.engine = Engine(self.data, self.receive)
        self.addCleanup(self.engine.close)
        self.entries = self.call("import.add", paths=[str(f) for f in self.files])["entries"]
        self.ids = [e["entry_id"] for e in self.entries]

    def receive(self, message):
        self.events.append(json.loads(json.dumps(message["params"])))
        if self.events[-1]["type"] == "finished":
            self.done.set()

    def call(self, method, *, error=False, **params):
        result = self.engine.handle({"protocol_version": 1, "request_id": uuid4().hex,
                                     "method": method, "params": params})
        key = "error" if error else "result"
        self.assertIn(key, result)
        return result[key]

    def plan(self, feature, options, *, error=False, ids=None, policy=None):
        return self.call("output.plan", feature_id=feature, schema_version=1,
                         policy=policy or {"mode": "custom", "root_dir": str(self.out)},
                         options=options, entry_ids=ids or self.ids, error=error)

    def run_plan(self, plan, **kwargs):
        self.done.clear()
        job = self.call("batch.start", plan_id=plan["plan_id"], **kwargs)
        self.assertTrue(self.done.wait(15), self.events[-3:])
        events = [e for e in self.events if e["job_id"] == job["job_id"]]
        self.assertEqual(events[-1]["type"], "finished")
        return events

    def success(self, feature, options, **kwargs):
        result = self.run_plan(self.plan(feature, options, **kwargs))
        self.assertEqual(result[-1]["payload"]["status"], "completed", result)
        return [event["payload"] for event in result if event["type"] == "succeeded"]

    def workbook(self, rows):
        book = Workbook()
        book.active.append(["文件名", "数据"])
        for row in rows:
            book.active.append(row)
        file = self.root / "清单.xlsx"
        book.save(file)
        book.close()
        return str(file)


class Images(LocalCase):
    def test_excel_matched_empty_does_clear_only_the_selected_field(self):
        file = self.workbook([("花 1",None)])
        options = {"target_format":"png","fields":{"author":{
            "enabled":True,"source":"excel","excel_file":file,"data_column":2}}}
        row, = self.success("metadata_edit",options,ids=self.ids[:1])
        fields = read_image_metadata(row["path"])
        self.assertFalse(fields["author"])
        self.assertEqual(fields["title"],"旧标题")
        self.assertEqual(read_image_metadata(self.files[0])["author"],"保留作者")

    def test_rename_only_preserves_bytes_and_order(self):
        with patch("engine.features.registry.load_source", side_effect=AssertionError("无需解码")):
            outputs = self.success("basic_process", {"enable_rename": True, "prefix_mode": "keep",
                                   "digits": 4, "start_index": 8}, ids=self.ids[::-1])
        for i, row in enumerate(outputs):
            dest = Path(row["path"])
            self.assertEqual(dest.name, f"花 {2-i}_000{8+i}.png")
            self.assertEqual(dest.read_bytes(), self.files[1-i].read_bytes())

    def test_rename_jpeg_keeps_exif_and_reports_rotated_size_without_full_resolution_decode(self):
        from engine.adapters.pages import source_size
        path = self.src / "转正.jpeg"
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (800, 240), "red").save(path, exif=exif)
        item, = self.call("import.add", paths=[str(path)])["entries"]
        with patch("engine.features.registry.load_source", side_effect=AssertionError("无需解码整图")):
            result, = self.success("basic_process", {"enable_rename": True}, ids=[item["entry_id"]])
        self.assertEqual(Path(result["path"]).read_bytes(), path.read_bytes())
        self.assertTrue(result["details"]["original_encoding"])
        self.assertEqual((result["width"], result["height"]), (240, 800))
        self.assertEqual(source_size(path), (240, 800))

    def test_rename_rejects_truncated_jpeg_and_corrupt_png_before_commit(self):
        jpeg = self.src / "断图.jpg"
        Image.new("RGB", (800, 600), "green").save(jpeg)
        jpeg.write_bytes(jpeg.read_bytes()[:-120])
        png = self.src / "坏块.png"
        data = bytearray(self.files[0].read_bytes())
        data[data.index(b"IDAT") + 8] ^= 0x20
        png.write_bytes(data)
        rows = self.call("import.add", paths=[str(jpeg), str(png)])["entries"]
        plan = self.plan("basic_process", {"enable_rename": True}, ids=[r["entry_id"] for r in rows])
        result = self.run_plan(plan)
        self.assertEqual(result[-1]["payload"]["batch"]["failed"], 2)
        self.assertFalse(any(Path(t["path"]).exists() for t in plan["targets"]))

    def test_compression_dpi_and_alpha(self):
        first, second = self.success("basic_process", {"enable_compress": True, "compress_mode": "size",
                                     "target_size_kb": 3, "enable_dpi": True, "dpi": 420})
        with Image.open(first["path"]) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (200, 100))
            self.assertEqual(image.info["dpi"], (420, 420))
            self.assertGreater(min(image.getpixel((0, 0))), 248)
        self.assertLessEqual(second["details"]["bytes"], 3072)
        webp = self.success("basic_process", {"enable_compress": True, "output_format": "webp",
                                             "quality": 62})
        self.assertEqual(webp[0]["details"]["quality"], 62)
        with Image.open(webp[0]["path"]) as image:
            self.assertEqual(image.format, "WEBP")
            self.assertEqual(image.getpixel((0, 0))[3], 0)
        self.plan("basic_process", {"digits": 40}, error=True)
        self.plan("basic_process", {"quality": False}, error=True)

    def test_metadata_selection_blank_and_preservation(self):
        entry = self.entries[0]
        response = self.call("metadata.read", entry_id=entry["entry_id"],
                             source_version=entry["source_version"])
        self.assertEqual(response["fields"]["title"]["value"], "旧标题")
        options = {"enable_convert": False, "fields": {
            "title": {"enabled": True, "value": ""},
            "description": {"enabled": True, "source": "filename"},
            "keywords": {"enabled": True, "value": "花卉;植物"},
        }}
        row = self.success("metadata_edit", options)[0]
        meta = read_image_metadata(row["path"])
        self.assertEqual(meta["author"], "保留作者")
        self.assertFalse(meta["title"])
        self.assertEqual(meta["description"], "花 1")
        self.assertIn("植物", meta["keywords"])
        clean = self.success("metadata_edit", {"clear_all": True, "target_format": "jpg"})[0]
        self.assertFalse(read_image_metadata(clean["path"])["title"])
        self.assertEqual(read_image_metadata(self.files[0])["title"], "旧标题")

    def test_excel_unmatched_is_not_a_request_to_erase(self):
        file = self.workbook([("花 1.png", "匹配作者")])
        options = {"fields": {"author": {"enabled": True, "source": "excel",
                                          "excel_file": file, "data_column": 2}}}
        result = self.run_plan(self.plan("metadata_edit", options))
        self.assertEqual(result[-1]["payload"]["batch"]["failed"], 1)
        matched, = [e["payload"] for e in result if e["type"]=="succeeded"]
        self.assertEqual(matched["order"], 1)
        self.assertEqual(read_image_metadata(matched["path"])["author"], "匹配作者")
        self.assertIn("未匹配", result[-2]["payload"]["reason"])
        self.assertFalse((self.out / "PixelFlow_output" / "花 2.jpg").exists())
        self.call("batch.resume", session_id=result[0]["session_id"], job_id=result[0]["job_id"],
                  mode="retry", error=True)
        prepared = self.plan("metadata_edit", options)
        self.workbook([("花 2", "修改")])
        result = self.run_plan(prepared, replace_unfinished=True)
        self.assertEqual(result[-1]["payload"]["batch"]["failed"], 2)

class Overlay(LocalCase):
    def test_excel_unmatched_skips_only_that_text_layer(self):
        file = self.workbook([("花 1.png","命中")])
        opts = {"elements":[{"name":"说明","type":"text","source":"excel","excelFile":file,"size":12},
                            {"name":"底标","type":"text","content":"tag","size":12}]}
        plan = self.plan("image_overlay",opts)
        self.assertNotIn("未匹配",str(plan["targets"][0]["warnings"]))
        self.assertIn("未匹配到 花 2.png",str(plan["targets"][1]["warnings"]))
        draft = self.call("preview.request", purpose="draft", entry_id=self.ids[1],
                          source_version=self.entries[1]["source_version"], options=opts,
                          feature_id="image_overlay", schema_version=1, revision=1,
                          viewport={"max_size": 512})
        box, = draft["details"]["layer_boxes"]
        self.assertEqual(box[0], 1)
        self.assertIn("未匹配到 花 2.png",draft["details"]["warning"])
        rows = [e["payload"] for e in self.run_plan(plan) if e["type"]=="succeeded"]
        self.assertEqual(len(rows),2)
        self.assertEqual([len(row["details"]["overlays"]) for row in rows],[2,1])
        self.assertEqual(rows[1]["details"]["overlays"][0]["content"],"tag")
        self.assertIn("未匹配",rows[1]["details"]["warning"])
        self.assertTrue(Path(rows[1]["path"]).is_file())

    def test_excel_duplicate_rows_follow_each_qt_processor(self):
        from engine.adapters.layers import content
        from engine.adapters.image_outputs import metadata_fields
        file = self.workbook([("花 1.png","  第一行  "),("花 1","  末行  "),("花 2",""),("花 2","第二行")])
        layer = {"type":"text","source":"excel","excelFile":file,"matchColumn":1,"dataColumn":2,"startRow":2}
        self.assertEqual(content(layer,self.files[0]),"  第一行  ")
        self.assertEqual(content(layer,self.files[0],page=True),"  末行  ")
        self.assertEqual(content(layer,self.files[1]),"")
        self.assertEqual(content(layer,self.files[1],page=True),"第二行")
        options = self.engine.features.normalize("metadata_edit",{"fields":{
            "author":{"enabled":True,"source":"excel","excel_file":file,"data_column":2}}})
        self.assertEqual(metadata_fields(options,self.files[0])["author"],"末行")
        row = self.success("image_overlay",{"elements":[layer]})[0]
        self.assertEqual(row["details"]["overlays"][0]["content"],"  第一行  ")

    def test_order_and_crop_and_opacity_match_preview(self):
        path = self.root / "标志.png"
        Image.new("RGBA", (50, 25), (10, 140, 40, 255)).save(path)
        layer = {"type": "image", "asset": str(path), "width": 50, "height": 25,
                 "margin": 0, "anchor": "bottom_right", "opacity": 50}
        hidden = {"type": "image", "visible": False}
        options = {"elements": [hidden, layer]}
        preview = self.call("preview.request", purpose="draft", entry_id=self.ids[0],
                            source_version=self.entries[0]["source_version"], options=options,
                            feature_id="image_overlay", schema_version=1, revision=1,
                            viewport={"max_size": 512})
        preview_path = self.data / "cache/previews" / (preview["resource_id"]+".png")
        row = self.success("image_overlay", options)[0]
        with Image.open(row["path"]) as saved, Image.open(preview_path) as draft:
            self.assertEqual(saved.tobytes(), draft.tobytes())
            self.assertEqual(saved.getpixel((199, 99)), (10, 140, 40, 128))
        self.assertEqual(row["details"]["overlays"][0]["position"], [150, 75])
        self.plan("image_overlay", {"elements": [dict(layer, opacity=101)]}, error=True)
        self.plan("image_overlay", {"elements": [{"type": "image"}]}, error=True)

    def test_legacy_aliases_and_excel_and_font_warning(self):
        workbook = self.workbook([("花 1", "一"), ("花 2", "二")])
        row = self.call("preset.save", feature_id="image_overlay", schema_version=1,
                        legacy=True, name="旧版", options={"elements": [
                            {"type": "text", "source": "excel", "excel_file": workbook,
                             "font_size": 15, "font_family": "Missing Name", "layout_mode": "anchor",
                             "anchor": "center_right", "v_align": "bottom"},
                            {"type": "text", "source": "filename", "x": 12, "y": 8},
                        ]})
        options = row["options"]
        self.assertEqual(options["elements"][0]["anchor"], "middle_right")
        plan = self.plan("image_overlay", options)
        self.assertIn("Missing Name", plan["targets"][0]["warnings"][0])
        events = self.run_plan(plan)
        self.assertEqual(events[-1]["payload"]["status"], "completed", events)
        first = next(e["payload"] for e in events if e["type"]=="succeeded")
        self.assertEqual(first["order"], 1)
        layers = first["details"]["overlays"]
        self.assertEqual([layer["content"] for layer in layers], ["一", "花 1"])
        self.assertEqual(layers[1]["position"], [12, 8])


class Documents(LocalCase):
    def test_excel_unmatched_page_keeps_document_and_reports_its_first_image(self):
        file = self.workbook([("花 1.png","第一张")])
        opts = {"format":"PDF","count_per_page":1,"overlay_layers":[
            {"name":"页面说明","type":"text","source":"excel","excelFile":file}]}
        plan = self.plan("img2doc",opts)
        self.assertIn("未匹配到 花 2.png",str(plan["targets"][0]["warnings"]))
        result = self.run_plan(plan)
        self.assertEqual(result[-1]["payload"]["status"],"completed",result)
        row, = [e["payload"] for e in result if e["type"]=="succeeded"]
        self.assertEqual(row["pages"],2)
        self.assertIn("未匹配到 花 2.png",str(row["warnings"]))
        self.assertEqual(sum("未匹配到 花 2.png" in text for text in row["warnings"]),1)
        for index in (0,1):
            draft = self.call("preview.request", purpose="draft", entry_id=self.ids[index],
                              entry_ids=self.ids, source_version=self.entries[index]["source_version"],
                              options=opts, feature_id="img2doc", schema_version=1, revision=index+1,
                              viewport={"max_size": 512})
            self.assertEqual(len(draft["details"]["layer_boxes"]),1-index)
        opts["count_per_page"]=2
        one = self.plan("img2doc",opts)
        self.assertNotIn("未匹配",str(one["targets"][0]["warnings"]))

    def test_document_excel_sort_is_distinct_from_text_lookup(self):
        from engine.features.documents import sorted_groups
        from engine.domain.output import OutputSource
        table = self.workbook([("款式.02",2), ("款式.02.png",20), ("款式.01.png",9),
                               ("SMALL",3), ("small",7), ("货号",4), ("货号",1)])
        options = self.engine.features.normalize("img2doc",{"sort_mode":"excel_sort","excel_path":table})
        names = ["款式.01.png","SMALL.png","货号.jpg","款式.02.png","small.jpg","未指定.png"]
        sources = [OutputSource(str(i),str(self.src/name)) for i,name in enumerate(names)]
        groups = sorted_groups(sources,options)
        self.assertEqual([s.entry_id for s in groups[0]],["2","3","1","4","0","5"])

    def test_first_image_of_every_page_drives_text_preflight(self):
        from unittest.mock import patch
        from engine.adapters.layers import text_warnings
        options = self.engine.features.normalize("img2doc",{"count_per_page":2,
                 "overlay_layers":[{"type":"text","source":"filename"}]})
        with patch("engine.adapters.layers.font_warning",side_effect=lambda _,text:("font",text)):
            self.assertEqual(text_warnings(options,["第一页.png","忽略.png","第二页.png"]),["第一页","第二页"])

    def test_pages_and_stored_readback(self):
        from pypdf import PdfReader
        from pptx import Presentation
        from docx import Document
        for fmt in ("PDF", "PPTX", "DOCX"):
            with self.subTest(format=fmt):
                options = {"format": fmt, "width_cm": 20, "height_cm": 10, "count_per_page": 1,
                           "overlay_layers": [{"type": "text", "source": "filename", "size": 12,
                                               "placement": "reserved", "anchor": "top_center"}]}
                plan = self.plan("img2doc", options, ids=self.ids[::-1])
                self.assertEqual(len(plan["targets"]), 1)
                self.assertEqual(plan["targets"][0]["inputs"], self.ids)
                events = self.run_plan(plan)
                self.assertEqual(events[-1]["payload"]["status"], "completed", events)
                record = events[-2]
                row = record["payload"]
                self.assertEqual(row["pages"], 2)
                path = row["path"]
                if fmt == "PDF":
                    doc = PdfReader(path)
                    self.assertEqual(len(doc.pages), 2)
                    self.assertTrue(any(i.image.mode == "RGBA" for i in doc.pages[0].images))
                elif fmt == "PPTX":
                    doc = Presentation(path)
                    self.assertEqual(len(doc.slides), 2)
                    self.assertEqual(doc.slides[1].shapes[0].name, "花 2.png")
                    self.assertEqual(doc.slides[0].shapes[1].name, "花 1")
                else:
                    doc = Document(path)
                    self.assertEqual(len(doc.paragraphs), 4)
                    self.assertTrue(doc.paragraphs[2].paragraph_format.page_break_before)
                    self.assertEqual(len(doc.inline_shapes), 2)
                for page in range(2):
                    preview = self.call("preview.request", purpose="draft", entry_id=self.ids[page],
                        source_version=self.entries[page]["source_version"], options=options, entry_ids=self.ids,
                        feature_id="img2doc", schema_version=1, revision=1, viewport={"max_size": 1536})
                    result = self.call("result.open", feature_id="img2doc", job_id=record["job_id"],
                        session_id=record["session_id"], entry_id=record["entry_id"],
                        artifact="main", page=page, output_version=row["output_version"],
                        viewport={"max_size": 1536})
                    root = self.data / "cache/previews"
                    with Image.open(root/(result["resource_id"]+".png")) as saved, \
                         Image.open(root/(preview["resource_id"]+".png")) as draft:
                        self.assertEqual(saved.size, (1200, 600))
                        self.assertEqual(saved.getpixel((600, 300)), (200, 80, 20, 255))
                        self.assertEqual(saved.getpixel((0, 0)), (255,255,255,255))
                        from PIL import ImageChops, ImageStat
                        diff = ImageStat.Stat(ImageChops.difference(saved,draft))
                        self.assertLess(max(diff.mean), 1)

    def test_excel_order_compression_and_missing_input(self):
        options = {"format": "PDF", "count_per_page": 2, "max_cols": 2,
                   "sort_mode": "excel_sort", "excel_path": self.workbook([("花 1", 10),("花 2", 2)]),
                   "uniform_ratio_enabled": True, "uniform_ratio_mode": "1:1",
                   "compress_enabled": True, "compress_format": "WEBP"}
        plan = self.plan("img2doc", options)
        self.assertEqual(plan["targets"][0]["inputs"], self.ids[::-1])
        result = self.run_plan(plan)
        self.assertEqual(result[-1]["payload"]["status"], "completed", result)
        self.assertEqual(result[-2]["payload"]["details"]["ratio"], 1)
        second = self.plan("img2doc", options)
        self.files[0].unlink()
        failed = self.run_plan(second)
        self.assertEqual(failed[-1]["payload"]["status"], "failed")
        self.assertFalse(Path(second["targets"][0]["path"]).exists())
