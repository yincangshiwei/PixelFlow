"""只在临时数据目录探测本机，不发起安装或网络下载。"""
import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4
from PIL import Image

from test_engine_features import LocalCase
from engine.adapters.runtime import Runtime
from engine.adapters.maintenance_storage import MaintenanceChange


class RuntimeCase(LocalCase):
    def wait(self):
        self.engine.runtime._thread.join(45)
        self.assertFalse(self.engine.runtime.busy)
        return self.call("runtime.get")

    def test_batch_preference_is_local_and_keeps_model_sessions(self):
        runtime = self.engine.runtime
        self.assertEqual(self.call("runtime.get")["settings"]["batchAcceleration"], "standard")
        for value in (None, 1, "false", True, "fast", ["high"]):
            self.call("runtime.update", patch={"batchAcceleration":value}, error=True)
        self.call("runtime.update", patch={"autoBatch":False}, error=True)
        self.assertEqual(runtime.settings["batchAcceleration"], "standard")
        with patch.object(runtime, "_sync") as sync:
            for level in ("high", "standard", "off"):
                state = self.call("runtime.update", patch={"batchAcceleration":level})
                self.assertEqual(state["settings"]["batchAcceleration"], level)
                self.assertEqual(Runtime(self.data).settings["batchAcceleration"], level)
            with patch("engine.adapters.runtime.atomic_json", side_effect=OSError("写盘失败")):
                self.call("runtime.update", patch={"batchAcceleration":"standard"}, error=True)
            self.assertEqual(runtime.settings["batchAcceleration"], "off")
            self.assertEqual(Runtime(self.data).settings["batchAcceleration"], "off")
            sync.assert_not_called()
        self.assertFalse((self.data/"models/matting/matting_settings.json").exists())
        for legacy, level in (({}, "standard"), ({"autoBatch":True}, "standard"),
                              ({"autoBatch":False}, "off"), ({"batchAcceleration":"fast"}, "standard"),
                              ({"batchAcceleration":"high", "autoBatch":False}, "high")):
            runtime.profile.write_text(json.dumps({"device":"cpu", **legacy}), encoding="utf-8")
            restored = Runtime(self.data).settings
            self.assertEqual(restored["batchAcceleration"], level)
            self.assertNotIn("autoBatch", restored)
            self.assertEqual(restored["device"], "cpu")

    def test_batch_preference_keeps_existing_plan_and_blocks_during_execution(self):
        plan = self.plan("transparent_image", {"enable_matting":False, "enable_layout":False})
        with patch.object(self.engine.previews.images, "clear") as clear:
            self.call("runtime.update", patch={"batchAcceleration":"off"})
            clear.assert_not_called()
        for manager, field in ((self.engine.batches, "_stop"), (self.engine.workflows, "active")):
            with patch.object(manager, field, object()):
                self.call("runtime.update", patch={"batchAcceleration":"high"}, error=True)
        self.assertEqual(self.engine.runtime.settings["batchAcceleration"], "off")
        self.assertEqual(self.run_plan(plan)[-1]["payload"]["status"], "completed")

    def test_validate_backend_and_persist(self):
        self.assertFalse(self.call("runtime.get")["settings"]["placeholder"])
        self.assertIn("放大", self.plan("upscale",{},error=True)["message"])
        for invalid in ({"model":"foo"}, {"placeholder":1}, {"device":"mps"},
                        {"proxy":"https://user:pass@invalid.example"},
                        {"mirror":"https://example.invalid/?auth=1"}, {"python":str(self.files[0])}):
            self.call("runtime.update",patch=invalid,error=True)
        self.call("runtime.update",patch={"placeholder":True,"device":"cpu"})
        self.assertTrue(Runtime(self.data).settings["placeholder"])
        result = self.success("upscale",{"engines":{"dlss5":{"nr_preset":"Preset #1",
                              "nr_style":"Natural", "protect_alpha":True, "warmup_frames":2}}})
        self.assertEqual(len(result),2)
        self.assertIn("LANCZOS", result[0]["details"]["backend"])
        with Image.open(result[0]["path"]) as image:
            self.assertEqual(image.size,(400,200))
            self.assertEqual(image.getpixel((0,0))[3],0)
        self.assertFalse(any(self.data.glob("**/*.dll")))

    def test_source_defaults_and_explicit_direct_connection(self):
        from core.runtime.env_manager import DEFAULT_GITHUB_PROXY,DEFAULT_PIP_INDEX_URL
        state = self.call("runtime.get")["settings"]
        self.assertEqual((state["mirror"],state["proxy"]),(DEFAULT_PIP_INDEX_URL,DEFAULT_GITHUB_PROXY))
        self.call("runtime.update",patch={"mirror":"","proxy":""})
        restored = Runtime(self.data).settings
        self.assertEqual((restored["mirror"],restored["proxy"]),("",""))

    def test_frozen_backend_required_on_retry(self):
        self.call("runtime.update",patch={"placeholder": True})
        plan = self.plan("upscale",{})
        with patch.object(self.engine.batches,"_process",side_effect=OSError("模拟处理失败")):
            events = self.run_plan(plan)
        self.assertEqual(events[-1]["payload"]["status"],"failed")
        self.call("runtime.update",patch={"placeholder":False})
        ids = {key: events[0][key] for key in ("session_id","job_id")}
        self.call("batch.resume",**ids,mode="retry",error=True)
        self.call("runtime.update",patch={"placeholder":True})
        self.done.clear()
        self.call("batch.resume",**ids,mode="retry")
        self.assertTrue(self.done.wait(10))
        self.assertEqual(self.events[-1]["payload"]["status"],"completed")

    def test_probe_does_not_share_input_or_remember_a_timeout(self):
        import sys,subprocess
        from core.runtime import env_manager as rt
        good=subprocess.CompletedProcess([],0,"3.12.0\n3\n12\n64\n","")
        with patch.dict(rt._python_probe_cache,{},clear=True), patch.object(
                rt.subprocess,"run",side_effect=[subprocess.TimeoutExpired("python",8),good]) as run:
            self.assertIsNone(rt._probe_python(sys.executable))
            self.assertEqual(rt._probe_python(sys.executable).version,"3.12.0")
            self.assertEqual(run.call_count,2)
            self.assertTrue(all(k.kwargs["stdin"]==subprocess.DEVNULL for k in run.call_args_list))

    def test_detect_real_host_and_cancel(self):
        self.call("runtime.start",action="run_script",error=True)
        task = self.call("runtime.start",action="detect")
        self.call("runtime.cancel",id=task["id"])
        self.assertIn(self.wait()["job"]["status"], ("cancelled","completed"))
        self.call("runtime.start",action="detect")
        state = self.wait()
        self.assertEqual(state["job"]["status"], "completed", state["job"])
        self.assertIn("pythons",state["report"])
        self.assertEqual(len(state["report"]["dlss"]["files"]),5)
        self.assertTrue(list((self.data/"logs/runtime").glob("*.log")))
        self.assertTrue(Path(state["root"]).is_relative_to(self.data))

    def test_uv_progress_reserves_completion_for_settings_commit(self):
        from io import BytesIO
        from core.runtime.env_manager import GitInfo, UvInfo, VcRedistInfo
        from engine.adapters import maintenance
        uv = UvInfo(found=True)
        def install(progress):
            for n in (10,60,95,100):
                progress("uv", n, "安装")
            return uv
        manager = Mock()
        manager.install_uv.side_effect = install
        manager.discover_pythons.return_value = []
        manager.resolve_uv.return_value = uv
        manager.resolve_git.return_value = GitInfo()
        manager.get_vc_redist.return_value = VcRedistInfo()
        plan = Mock(display="ok", index_url="", driver_ok=True)
        plan.nvidia.display = "test"
        sink = BytesIO()
        with patch.object(maintenance, "get_runtime_manager", return_value=manager), \
                patch.object(maintenance, "plan_torch_install", return_value=plan):
            maintenance.run_task("install_uv", "ben3", sink)
        rows = [json.loads(line) for line in sink.getvalue().splitlines()]
        self.assertEqual([r["percent"] for r in rows if "percent" in r], [10,60,95,96,98,99])
        self.assertEqual(rows[-1]["stage"], "done")

    def test_maintenance_settings_error_identifies_stage_and_file(self):
        path = self.data/"runtime/runtime_settings.json"
        with patch.object(self.engine.runtime,"_sync",side_effect=PermissionError(13,"permission denied",str(path))):
            self.call("runtime.start",action="install_uv")
            job = self.wait()["job"]
        self.assertEqual(job["status"],"failed")
        for hint in ("同步环境维护配置失败","访问被拒绝",str(path)):
            self.assertIn(hint,job["message"])

    def test_progress_and_stderr_survive_failed_install_without_credentials(self):
        # 用真正的子进程模拟快速连续的安装阶段以及进程异常退出。
        code = (
            "import sys,json\n"
            "assert sys.stdin.buffer.readline() == b'start\\n'\n"
            "for n in (15,60,80):\n"
            " print(json.dumps(dict(percent=n,stage='uv',message=f'step {n} secret=PRIVATE')))\n"
            "print('[WinError 32] used by another program https://host.invalid/x?token=PRIVATE',file=sys.stderr)\n"
            "sys.exit(9)\n"
        )
        popen = subprocess.Popen
        def isolated(cmd,**kw):
            if "--maintenance" in cmd:
                cmd = [sys.executable, "-B", "-c", code]
            return popen(cmd,**kw)
        with patch("engine.adapters.runtime.subprocess.Popen", side_effect=isolated):
            self.call("runtime.start",action="install_uv")
            job = self.wait()["job"]
        self.assertEqual(job["status"], "failed")
        self.assertEqual([r["percent"] for r in job["events"]], [15,60,80,-1])
        for hint in ("退出码 9", "WinError 32", "文件正在被占用", str(self.data/"runtime/uv")):
            self.assertIn(hint, job["message"])
        self.assertNotIn("PRIVATE",str(job))
        files = list((self.data/"logs/runtime").glob("*.log"))
        self.assertTrue(files)
        self.assertTrue(all("PRIVATE" not in f.read_text(encoding="utf-8") for f in files))
        history = self.call("history.list",area="runtime")["batches"]
        self.assertIn("环境维护", history[0]["label"])
        reports = self.call("history.query", area="runtime",level="error",term="占用")
        row, = reports["rows"]
        self.assertIn("安装或修复 uv",row["job"])
        self.assertIn("WinError 32",row["text"])
        self.assertNotIn("PRIVATE",row["detail"])
        for first in self.call("history.query", area="runtime", limit=2)["rows"]:
            self.assertIn("step",first["text"])
        page = self.call("history.query",area="runtime",limit=2)
        self.assertTrue(page["cursor"])
        self.assertEqual(len(self.call("history.query",area="runtime",cursor=page["cursor"])["rows"]),2)
        self.call("history.query", area="runtime", batch="../outside",error=True)

    def test_maintenance_log_write_denied_keeps_original_failure(self):
        rt = self.engine.runtime
        path = self.data/"logs/runtime"
        original = Path.open
        def deny(file, *args, **kwargs):
            if file.parent == path:
                raise PermissionError(13,"permission denied",str(file))
            return original(file,*args,**kwargs)
        with self.assertLogs(level="WARNING"), patch.object(Path,"open",deny), patch(
                "engine.adapters.runtime.subprocess.Popen",side_effect=OSError("worker unavailable")):
            self.call("runtime.start",action="detect")
            job = self.wait()["job"]
        self.assertEqual(job["status"],"failed")
        self.assertIn("worker unavailable", job["message"])
        self.assertIn("本机维护日志写入失败", job["log_error"])
        self.assertIn("读写权限", job["log_error"])
        self.assertIn(str(path), job["log_error"])
        self.assertEqual(job["events"][-1]["message"], job["message"])

    def test_history_directory_denial_does_not_masquerade_as_empty_history(self):
        path = self.data/"logs/runtime"
        self.assertFalse(self.call("history.list", area="runtime")["batches"])
        with patch.object(Path,"iterdir",side_effect=PermissionError(13,"permission denied",str(path))):
            for method in ("history.list","history.query"):
                result = self.call(method, area="runtime",error=True)
                self.assertIn(str(path),result["message"])
                self.assertIn("读写权限",result["message"])

    def test_save_and_restore_failure_report_both_paths(self):
        a,b = self.data/"first.json",self.data/"second.json"
        with patch.object(self.engine.runtime,"_sync",side_effect=[
                PermissionError(13,"permission denied",str(a)),OSError(28,"no space left",str(b))]):
            problem = self.call("runtime.update",patch={"device":"cpu"},error=True)
        for value in ("读写权限","磁盘空间不足",str(a),str(b)):
            self.assertIn(value,problem["message"])
        self.assertEqual(self.call("runtime.get")["settings"]["device"],"auto")

    def test_backup_is_restored_when_child_cannot_start(self):
        rt = self.engine.runtime
        folder = rt.directory/"envs/ben2"
        folder.mkdir(parents=True)
        old = folder/"old.txt"
        old.write_text("test")
        with patch("engine.adapters.runtime.subprocess.Popen",side_effect=OSError("child unavailable")):
            self.call("runtime.start",action="rebuild",model="ben2")
            task = self.wait()["job"]
        self.assertEqual(task["status"],"failed")
        self.assertIn("已恢复",task["message"])
        self.assertEqual(old.read_text(),"test")
        self.call("runtime.update",patch={"enginePath":str(self.src),"ben2":str(self.src)})
        for action in ("install_dlss","download"):
            self.call("runtime.start",action=action,model="ben2",error=True)
        self.assertEqual(len(list(self.src.iterdir())),2)

    def test_model_readiness_does_not_change_preset_or_other_model(self):
        rt = self.engine.runtime
        state = self.call("runtime.get")
        self.assertEqual(list(state["models"]),["ben3","ben2","rmbg2"])
        key = dict(feature_id="transparent_image",schema_version=1)
        opts = {"matting_model":"rmbg2","enable_matting":True,"matting_refine":True}
        self.call("preset.save",**key,name="离线",options=opts)
        saved = self.call("preset.load",**key,name="离线")["options"]
        self.assertEqual(saved["matting_model"],"rmbg2")
        self.assertFalse(saved["matting_refine"])
        self.assertIn("环境",self.call("runtime.update",patch={"model":"rmbg2"},error=True)["message"])
        info = state["models"]["rmbg2"]
        py = Path(info["python"])
        py.parent.mkdir(parents=True)
        py.write_bytes(b"test")
        meta = Path(info["env_dir"])/"env_meta.json"
        meta.write_text("{")
        self.assertFalse(self.call("runtime.get")["models"]["rmbg2"]["ready"])
        meta.write_text('{"ready":true,"torch_cuda_available":false}')
        folder = Path(info["default_dir"])
        folder.mkdir(parents=True)
        w = folder/"model.safetensors"
        w.touch()
        self.assertIn("权重",self.call("runtime.update",patch={"model":"rmbg2"},error=True)["message"])
        w.write_bytes(b"test")
        self.assertIn("CUDA",self.call("runtime.update",patch={"device":"cuda","model":"rmbg2"},error=True)["message"])
        self.assertEqual((rt.settings["model"],rt.settings["device"]),("ben3","auto"))
        self.call("runtime.update",patch={"model":"rmbg2"})
        self.assertEqual(Runtime(self.data).settings["model"],"rmbg2")
        self.assertEqual(self.call("runtime.get")["models"]["ben2"]["weight"],"")
        w.unlink()
        with self.assertRaisesRegex(ValueError,"权重"):
            rt._check_model("rmbg2",rt.settings)
        self.assertEqual(self.call("preset.peek",**key,name="离线")["options"],saved)

    def test_checkpoints_use_the_same_file_in_settings_and_inference(self):
        from core.matting.model_manager import MattingModelManager
        folder = self.data/"自定义模型"
        folder.mkdir()
        custom = folder/"手工命名.pth"
        preferred = folder/"model.safetensors"
        preferred.touch()
        custom.write_bytes(b"test")
        self.call("runtime.update",patch={"ben2":str(folder)})
        def selected(path):
            state = self.call("runtime.get")["models"]
            self.assertEqual(state["ben2"]["weight"],str(path) if path else "")
            self.assertFalse(state["rmbg2"]["weight"])
            with patch("core.matting.model_manager._models_root",return_value=self.engine.runtime.models):
                manager = MattingModelManager()
                self.assertEqual(manager.resolve_weight_file("ben2"),path)
        selected(custom)
        preferred.write_bytes(b"preferred")
        selected(preferred)
        self.call("runtime.update",patch={"ben2":str(custom)})
        selected(custom)
        from core.matting.workers.ben2_worker import _load_model
        ben = Mock()
        with patch.dict(sys.modules,{"torch":Mock(),"ben2":ben}):
            _load_model(str(folder),str(custom),"cpu")
            ben.BEN_Base.return_value.loadcheckpoints.assert_called_once_with(str(custom))
            ben.BEN_Base.from_pretrained.assert_not_called()
        custom.unlink()
        selected(None)

    def test_workers_load_the_selected_file_even_beside_default_weights(self):
        from core.matting.workers.ben2_worker import _load_model as ben2
        from core.matting.workers.rmbg2_worker import _load_model as rmbg2
        folder = self.data/"两套权重"
        folder.mkdir()
        renamed = folder/"自定义.safetensors"
        standard = folder/"model.safetensors"
        binary = folder/"pytorch_model.bin"
        for file in (renamed,standard,binary):
            file.write_bytes(b"weights")
        (folder/"config.json").write_text("{}")
        torch,ben,transformers,safe = Mock(),Mock(),Mock(),Mock()
        segment = transformers.AutoModelForImageSegmentation
        torch.load.return_value = {"model_state_dict":{"data":1}}
        with patch.dict(sys.modules,{"torch":torch,"ben2":ben,"transformers":transformers,
                                     "safetensors.torch":safe}):
            for loader in (ben2,rmbg2):
                model,device = loader(str(folder),str(renamed),"cpu")
                self.assertEqual(device,"cpu")
                safe.load_model.assert_called_with(model,str(renamed),strict=True,device="cpu")
            ben.BEN_Base.from_pretrained.assert_not_called()
            segment.from_pretrained.assert_not_called()
            model,_ = ben2(str(folder),str(binary),"cpu")
            torch.load.assert_called_once_with(str(binary),map_location="cpu",weights_only=True)
            model.load_state_dict.assert_called_once_with({"data":1},strict=True)
            for file,safe_format in ((binary,False),(standard,True)):
                rmbg2(str(folder),str(file),"cpu")
                segment.from_pretrained.assert_called_with(str(folder),trust_remote_code=True,
                                                            local_files_only=True,use_safetensors=safe_format)
            for loader in (ben2,rmbg2):
                renamed.write_bytes(b"")
                with self.assertRaisesRegex(RuntimeError,"为空"):
                    loader(str(folder),str(renamed),"cpu")
                renamed.unlink()
                with self.assertRaisesRegex(RuntimeError,"不存在"):
                    loader(str(folder),str(renamed),"cpu")

    def change(self,action):
        return MaintenanceChange(self.data,{"id":uuid4().hex,"action":action,"model":"ben2"})

    def test_maintenance_crash_restores_managed_folders_on_restart(self):
        for action in ("rebuild","download","install_dlss","install_uv","repair"):
            with self.subTest(action=action):
                change = self.change(action)
                change.path.mkdir(parents=True,exist_ok=True)
                old = change.path/"original"
                old.write_text(action)
                change.prepare(lambda **_:None,lambda:False)
                change.path.mkdir(exist_ok=True)
                old.write_text("partial")
                restarted = Runtime(self.data)
                self.assertEqual(restarted.job["stage"],"recovery")
                self.assertIn("已恢复",restarted.job["message"])
                self.assertEqual(old.read_text(),action)
                self.assertEqual((change.partial/"original").read_text(),"partial")
                self.assertFalse(change.marker.exists())
                self.assertIsNone(Runtime(self.data).job)

    def test_first_install_crash_quarantines_partial_weights_and_rejects_bad_marker(self):
        change = self.change("download")
        change.prepare(lambda **_:None,lambda:False)
        change.path.mkdir(parents=True)
        (change.path/"model.safetensors").write_bytes(b"incomplete")
        self.assertFalse(Runtime(self.data).get()["models"]["ben2"]["weight"])
        self.assertTrue((change.partial/"model.safetensors").exists())
        change.marker.write_text(json.dumps({**change.job,"model":"../../outside","had_original":True}))
        restarted = Runtime(self.data)
        self.assertIn("恢复未完成",restarted.job["message"])
        with self.assertRaisesRegex(ValueError,"恢复未完成"):
            restarted.start("rebuild")
        self.assertTrue(change.marker.exists())

    def test_cancel_running_installer_restores_backup_and_allows_new_probe(self):
        change = self.change("rebuild")
        change.path.mkdir(parents=True)
        old = change.path/"installed"
        old.write_text("keep")
        marker = change.path/"partial"
        # 使用真正的子进程和进度管道，只替换安装负载，绝不下载第三方依赖。
        code = ("import sys, time, pathlib, subprocess\n"
                "assert sys.stdin.buffer.readline()==b'start\\n'\n"
                "child=subprocess.Popen([sys.executable,'-c','import time;time.sleep(25)'])\n"
                "p=pathlib.Path(sys.argv[1]);p.parent.mkdir();p.write_text('installing')\n"
                "time.sleep(25)")
        popen = subprocess.Popen
        def isolated(cmd,**kw):
            if "--maintenance" in cmd:
                cmd = [sys.executable,"-B","-c",code,str(marker)]
            return popen(cmd,**kw)
        with patch("engine.adapters.runtime.subprocess.Popen",side_effect=isolated):
            job = self.call("runtime.start",action="rebuild",model="ben2")
            deadline = time.monotonic()+10
            while not marker.exists() and self.engine.runtime.busy and time.monotonic()<deadline:
                time.sleep(.05)
            self.assertTrue(marker.exists(),self.engine.runtime.job)
            started = time.monotonic()
            self.call("runtime.cancel",id=job["id"])
            result = self.wait()["job"]
            self.assertLess(time.monotonic()-started,8,"需停止依赖子进程，不能等安装自然结束")
        self.assertEqual(result["status"],"cancelled")
        self.assertIn("恢复备份",result["message"])
        self.assertEqual(old.read_text(),"keep")
        self.assertFalse(change.marker.exists())
        self.call("runtime.start",action="check_env")
        self.assertEqual(self.wait()["job"]["status"],"failed")
        self.call("runtime.start",action="detect")
        self.assertEqual(self.wait()["job"]["status"],"completed")
