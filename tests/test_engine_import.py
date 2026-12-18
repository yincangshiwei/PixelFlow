"""真实容器、受限外链与缓存的生命周期。测试不访问网络或系统剪贴板。"""
import base64
import os
import time
from pathlib import Path
from unittest.mock import patch

from docx import Document
from pypdf import PdfWriter
from reportlab.pdfgen.canvas import Canvas

from engine.adapters.materials import Materials
from test_engine_features import LocalCase


class ImportTests(LocalCase):
    def add(self, *paths):
        return self.call("import.add",paths=[str(p) for p in paths])

    def test_recursive_containers_and_duplicates(self):
        doc = Document()
        doc.add_picture(str(self.files[0]))
        doc.save(str(self.root/"图.docx"))
        canvas = Canvas(str(self.root/"图.pdf"))
        canvas.drawImage(str(self.files[1]),0,0,mask="auto")
        canvas.save()
        img = base64.b64encode(self.files[0].read_bytes()).decode()
        html = self.root/"网页.html"
        html.write_text(f'<img src="data:image/png;base64,{img}">')
        result = self.add(self.root/"图.docx",self.root/"图.pdf",html)
        self.assertEqual([e["source"] for e in result["entries"]],["docx_extract","pdf_extract"],result)
        self.assertTrue(all(Path(e["path"]).is_file() and e["origin"] for e in result["entries"]))
        self.assertIn("内容重复",[s["reason"] for s in result["skipped"]])
        self.assertEqual(len(self.add(html)["entries"]),0)

    def test_external_refs_require_approval_and_expire(self):
        html = self.src/"链接.xhtml"
        html.write_text('<img src="花%201.png"><img src="https://example.org/image/a.png?signature=abc">',encoding="utf-8")
        with patch("engine.adapters.extraction._remote",side_effect=OSError("下载失败")) as download:
            plan = self.add(html)
            self.assertFalse(download.called)
            self.assertFalse(plan["entries"])
            refs = plan["references"]
            self.assertEqual(len(refs),2)
            self.assertNotIn("signature",str(refs))
            ids = [r["id"] for r in refs]
            result = self.call("import.references",ids=ids)
            self.assertEqual(len(result["entries"]),1,result)
            self.assertIn("下载失败",str(result["skipped"]))
            self.call("import.references",ids=ids,error=True)
            ids = [r["id"] for r in self.add(html)["references"]]
            self.add(self.src/"花 1.png")
            self.call("import.references",ids=ids,error=True)

    def test_corrupt_and_encrypted_documents(self):
        empty = self.root/"空"
        empty.mkdir()
        encrypted = self.root/"保护.pdf"
        bad = self.root/"损坏.docx"
        bad.write_bytes(b"invalid")
        writer = PdfWriter()
        writer.add_blank_page(200,200)
        writer.encrypt("test")
        writer.write(encrypted)
        result = self.add(empty,encrypted,bad,self.root/"没有.pdf")
        self.assertFalse(result["entries"])
        self.assertEqual(len(result["skipped"]),4)
        self.assertIn("加密",str(result["skipped"]))

    def test_cached_source_stays_for_session_only(self):
        clipboard = self.data/"cache/clipboard"
        clipboard.mkdir(parents=True)
        files = [clipboard/f.name for f in self.files]
        for f,original in zip(files,self.files):
            f.write_bytes(original.read_bytes())
        entries = self.add(*files)["entries"]
        self.assertEqual(entries[0]["source"],"paste_bitmap")
        self.success("basic_process",{"enable_format":True,"output_format":"jpg"},ids=[entries[0]["entry_id"]])
        stale = time.time()-8*86400
        for entry in entries:
            os.utime(entry["path"],(stale,stale))
        self.call("import.clear")
        Materials(self.data)
        self.assertTrue(Path(entries[0]["path"]).exists())
        self.assertFalse(Path(entries[1]["path"]).exists())
