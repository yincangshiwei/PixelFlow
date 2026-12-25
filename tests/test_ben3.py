"""BEN3 模型管理与 Worker 协议。离线测试无需在主程序安装 torch。"""
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, Mock, patch

import numpy as np
from PIL import Image

from core.matting.model_manager import MattingModelManager, find_weight_file
from core.matting.model_registry import get_model_info
from core.matting.workers import ben3_worker
from engine.adapters.runtime import Runtime
from engine.features.transparent import normalize_options


class Ben3Test(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.enterContext(patch("config.MATTING_SETTINGS_PATH", self.root/"test.json", create=True))

    def test_defaults_keep_old_desktop_and_preset_models(self):
        runtime = Runtime(self.root)
        self.assertEqual(runtime.settings["model"], "ben3")
        runtime.directory.mkdir(exist_ok=True)
        runtime.profile.write_text('{"model":"ben2","ben2":"legacy"}', encoding="utf8")
        settings = Runtime(self.root).settings
        self.assertEqual((settings["model"], settings["ben2"], settings["ben3"]), ("ben2", "legacy", ""))
        self.assertEqual(normalize_options({})["matting_model"], "ben3")
        self.assertEqual(normalize_options({}, legacy=True)["matting_model"], "ben2")
        for model in ("ben3","ben2","rmbg2"):
            options = normalize_options(dict(enable_matting=True,matting_model=model,matting_refine=True))
            self.assertEqual(options["matting_model"], model)
            self.assertEqual(options["matting_refine"], model=="ben2")

    def test_maintenance_without_model_uses_saved_preference(self):
        runtime = Runtime(self.root)
        with patch.object(runtime, "_work"):
            for model in ("ben3", "ben2", "rmbg2"):
                runtime.settings["model"] = model
                self.assertEqual(runtime.start("check_env")["model"], model)
                runtime._thread.join()

    def test_exact_weight_and_forced_device(self):
        safe = self.root/"ben3.safetensors"
        pth = self.root/"ben3.pth"
        custom = self.root/"手动指定.safetensors"
        for weight in pth, safe, custom:
            weight.write_bytes(b"model")
        self.assertEqual(find_weight_file("ben3", self.root), safe)
        model, torch = Mock(), Mock()
        torch.cuda.is_available.return_value = False
        with patch.dict(sys.modules, {"torch":torch, "ben3":model}):
            _, device = ben3_worker._load_model(str(self.root),str(custom),"auto")
            self.assertEqual(device,"cpu")
            model.BEN3.assert_called_once_with(str(custom),device="cpu")
            custom.unlink()
            with self.assertRaisesRegex(RuntimeError,"指定"):
                ben3_worker._load_model(str(self.root),str(custom),"cpu")
            with self.assertRaisesRegex(RuntimeError,"CUDA"):
                ben3_worker._load_model(str(self.root),None,"cuda")
            torch.cuda.is_available.return_value = True
            torch.ones.return_value = MagicMock()
            torch.ones.return_value.__add__.return_value.sum.return_value.item.return_value = 4
            ben3_worker._load_model(str(self.root),None,"auto")
            torch.ones.assert_called_once_with(2, device="cuda")
            model.BEN3.assert_called_with(str(safe),device="cuda")

    def test_download_only_pinned_safetensors_domestic_first(self):
        meta = get_model_info("ben3")
        self.assertEqual(meta.source, "modelscope")
        self.assertEqual(meta.page_url, "https://www.modelscope.cn/models/PramaLLC/BEN3")
        progress = Mock()
        def download(dest, sources, size, sha256, notify, *, part_dir):
            self.assertEqual(dest, self.root / "ben3/ben3.safetensors")
            self.assertEqual(part_dir, self.root / ".ben3-parts")
            self.assertEqual(size, 464466072)
            self.assertEqual(sha256, "07f3d2081eed076edc66ee9fd70531f507f6b9ee6d56e9ebc0627889b6d5dc9e")
            ms_revision = "1f64c58b9b4d8ef834e2efd4dadf2653f9f9d7f5"
            hf_revision = "65375e59851e9ce58ca5033bfa44f4ff75aa00d5"
            self.assertEqual([url for _, url in sources], [
                f"{meta.page_url}/resolve/{ms_revision}/ben3.safetensors",
                f"https://hf-mirror.com/PramaLLC/BEN3/resolve/{hf_revision}/ben3.safetensors",
                f"https://huggingface.co/PramaLLC/BEN3/resolve/{hf_revision}/ben3.safetensors",
            ])
            notify("下载 · ModelScope", size // 2)
            dest.write_bytes(b"fixture")
        with patch("config.MODELS_DIR", self.root), \
             patch("core.runtime.model_download.download_file", side_effect=download):
            MattingModelManager()._download_sync("ben3", progress)
        progress.assert_any_call("ben3", 50, "下载 · ModelScope")
        self.assertEqual(progress.call_args.args[1], 100)

    def test_legacy_modelscope_snapshots_use_local_cache_and_hide_tokens(self):
        with patch("config.RUNTIME_DIR", self.root), \
             patch("core.runtime.env_manager.get_runtime_manager") as manager, \
             patch("core.runtime.env_manager._run") as run:
            manager.return_value.model_python.return_value = self.root / "python.exe"
            run.return_value = Mock(returncode=1, stderr="Authorization: Bearer sensitive-token")
            for model in ("ben2", "rmbg2"):
                meta = get_model_info(model)
                self.assertEqual(meta.source, "modelscope")
                self.assertTrue(meta.page_url.startswith("https://www.modelscope.cn/models/"))
                with self.assertRaisesRegex(RuntimeError, "ModelScope") as error:
                    MattingModelManager()._download_modelscope(meta, self.root, None)
                self.assertNotIn("sensitive-token", str(error.exception))
                env = run.call_args.kwargs["env"]
                self.assertEqual(env["MODELSCOPE_API_TOKEN"], "")
                self.assertEqual(Path(env["MODELSCOPE_CREDENTIALS_PATH"]), self.root/"cache/modelscope")
                self.assertEqual(env["MODELSCOPE_ENDPOINT"], "https://www.modelscope.cn")
                self.assertEqual(Path(env["MODELSCOPE_CACHE"]), self.root/"cache/modelscope/hub")
                self.assertIn(meta.repo_id, run.call_args.args[0][-1])

    def test_modelscope_disk_error_has_real_path_and_action(self):
        with patch("core.runtime.env_manager.get_runtime_manager"), patch("core.runtime.env_manager._run") as run:
            run.return_value = Mock(returncode=1, stderr="PermissionError: [WinError 5] Access is denied")
            with self.assertRaisesRegex(RuntimeError, "WinError 5") as error:
                MattingModelManager()._download_modelscope(get_model_info("ben2"), self.root, None)
            self.assertIn(str(self.root), str(error.exception))
            self.assertIn("BEN2", str(error.exception))
            self.assertIn("权限", str(error.exception))

    def test_worker_single_and_batch_outputs(self):
        items = []
        sizes = [(3,5),(6,2)]
        for index, size in enumerate(sizes):
            image = self.root/f"{index}.png"
            Image.new("RGB",size,"blue").save(image)
            items.append({"input":str(image),"output":str(self.root/f"遮罩{index}.png")})
        model = Mock()
        model.predict_masks.side_effect = lambda images: [
            np.full((image.height, image.width), 34+i, dtype=np.uint8) for i, image in enumerate(images)
        ]
        foreground = self.root/"前景.png"
        requests = [{"cmd":"infer","input":items[0]["input"],"output":str(foreground)},
                    {"cmd":"infer_batch","items":items}, {"cmd":"shutdown"}]
        lines = io.StringIO("\n".join(map(json.dumps,requests)))
        with patch.object(ben3_worker, "_load_model",return_value=(model,"cpu")), \
             patch("sys.stdin", lines), patch("sys.stdout", io.StringIO()) as output:
            self.assertEqual(ben3_worker.main(["--serve"]),0)
        ready, one, many, bye = map(json.loads,output.getvalue().splitlines())
        self.assertEqual((ready["event"],ready["device"],bye["event"]),("ready","cpu","bye"))
        self.assertEqual((one["output_kind"],many["batch_size"],many["output_kind"]),("rgba",2,"mask"))
        self.assertEqual(model.predict_masks.call_count,2)
        with Image.open(foreground) as image:
            self.assertEqual(image.getpixel((0,0)),(0,0,255,34))
        for i, item in enumerate(items):
            with Image.open(item["output"]) as mask:
                self.assertEqual((mask.mode,mask.size,mask.getpixel((0,0))),("L",sizes[i],34+i))
