"""用轻量模型替身核对抠图权重选择、参数绑定和兼容路径。"""
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from core.matting.workers import ben2_worker, ben3_worker, pixelflow_checkpoint as checkpoint, rmbg2_worker


class CheckpointTest(unittest.TestCase):
    def setUp(self):
        self.torch = Mock()
        self.register = self.torch.nn.modules.module.register_module_parameter_registration_hook
        self.package = SimpleNamespace()
        self.tensor = SimpleNamespace(shape=(2, 4), dtype="float32", is_meta=False)
        self.expected = {"w": self.tensor}
        self.state = {"w": self.tensor}
        self.load = Mock()
        self.build = Mock()
        self.read = Mock()
        case = self

        class Network:
            def __init__(self):
                case.build(type(self))

            def state_dict(self, *, keep_vars):
                case.assertTrue(keep_vars)
                return case.expected

            def load_state_dict(self, state, strict=True, assign=False):
                return case.load(state, strict=strict, assign=assign)

            def parameters(self):
                return [case.tensor]

            def buffers(self):
                return []

        def wrapper(path, device):
            net = self.package.DPTSegmentation()
            self.read(path, device)
            net.load_state_dict(self.state, strict=True)
            return net

        self.base = self.package.DPTSegmentation = Network
        self.package.BEN3 = wrapper
        self.ben3 = SimpleNamespace(BEN3=wrapper, model=self.package, __version__="0.1.0")
        self.enterContext(patch.dict(sys.modules, {"ben3": self.ben3, "torch": self.torch}))
        self.file = Path("自选.safetensors")

    def test_ben3_wrapper_uses_strict_assignment_and_restores_both_hooks(self):
        net = ben3_worker._load_weights(self.file, "cuda")
        self.assertIsInstance(net, self.base)
        self.read.assert_called_once_with(str(self.file), "cuda")
        self.load.assert_called_once_with(self.state, strict=True, assign=True)
        self.assertIs(self.package.DPTSegmentation, self.base)
        self.register.return_value.remove.assert_called_once_with()

    def test_layout_mismatch_rebuilds_with_original_factory(self):
        for state in ({}, {"different": self.tensor},
                      {"w": SimpleNamespace(shape=(2, 4), dtype="float16")},
                      {"w": SimpleNamespace(shape=(4, 2), dtype="float32")}):
            with self.subTest(state=state):
                self.state = state
                self.load.reset_mock()
                net = ben3_worker._load_weights(self.file, "cpu")
                self.assertIs(type(net), self.base)
                self.load.assert_called_once_with(state, strict=True, assign=False)
                self.assertIs(self.package.DPTSegmentation, self.base)
        self.assertEqual(self.register.return_value.remove.call_count, 4)

    def test_custom_version_and_pth_use_normal_wrapper(self):
        ben3_worker._load_weights(Path("ben3.pth"), "cpu")
        self.ben3.__version__ = "custom"
        ben3_worker._load_weights(self.file, "cpu")
        self.register.assert_not_called()
        self.assertEqual(self.load.call_count, 2)

    def test_read_and_allocation_errors_are_not_retried(self):
        self.read.side_effect = OSError("broken")
        with self.assertRaisesRegex(OSError, "broken"):
            ben3_worker._load_weights(self.file, "cuda")
        self.assertIs(self.package.DPTSegmentation, self.base)
        self.build.side_effect = RuntimeError("CUBLAS_STATUS_ALLOC_FAILED")
        with self.assertRaisesRegex(RuntimeError, "ALLOC_FAILED"):
            ben3_worker._load_weights(self.file, "cuda")
        self.assertEqual(self.build.call_count, 2)
        self.read.assert_called_once()
        self.assertIs(self.package.DPTSegmentation, self.base)
        self.assertEqual(self.register.return_value.remove.call_count, 2)

    def test_shared_parameters_and_uninitialized_buffers_are_not_accepted(self):
        self.expected["alias"] = self.tensor
        net = self.base()
        with self.assertRaises(checkpoint.IncompatibleLayout):
            checkpoint.assign_weights(net, self.expected)
        self.load.assert_not_called()
        del self.expected["alias"]
        net.buffers = lambda: [SimpleNamespace(is_meta=True)]
        with self.assertRaises(checkpoint.IncompatibleLayout):
            checkpoint.assign_weights(net, self.state)

    def test_old_torch_or_incompatible_constructor_retries_from_scratch(self):
        self.build.side_effect = [NotImplementedError("meta unsupported"), None]
        net = ben3_worker._load_weights(self.file, "cpu")
        self.assertIs(type(net), self.base)
        self.register.return_value.remove.assert_called_once_with()
        self.build.side_effect = None
        self.load.side_effect = [TypeError("assign"), None]
        self.assertIs(type(ben3_worker._load_weights(self.file, "cpu")), self.base)
        self.assertIs(self.package.DPTSegmentation, self.base)


class WorkerWeightsTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.folder / "model.safetensors"
        self.file.write_bytes(b"fixture")
        self.config = self.folder / "config.json"
        self.config.write_text('{"architectures":["PramaBEN_Base"],"torch_dtype":"float32"}', encoding="utf8")
        self.ben = Mock()
        self.ben.__module__ = "ben2.modeling_ben2"
        self.ben._hub_mixin_init_parameters = {"self": None}
        self.ben._hub_mixin_inject_config = False
        self.transformers = Mock()
        self.segment = self.transformers.AutoModelForImageSegmentation
        self.enterContext(patch.dict(os.environ, PF_MATTING_IMPORTS=""))
        self.enterContext(patch.dict(sys.modules, {
            "torch": Mock(), "ben2": SimpleNamespace(BEN_Base=self.ben), "transformers": self.transformers,
        }))
        self.assign = self.enterContext(patch.object(ben2_worker, "try_assign_safetensors"))

    def test_ben2_prefers_complete_standard_weights_and_keeps_device_precision(self):
        (self.folder / "BEN2_Base.pth").write_bytes(b"other")
        with patch.object(ben2_worker, "prepare_device", return_value="cuda"):
            model, device = ben2_worker._load_model(str(self.folder), None, "auto")
        self.assertIs(model, self.assign.return_value)
        self.assign.assert_called_once_with(self.ben, self.file)
        self.ben.from_pretrained.assert_not_called()
        self.assertEqual(device, "cuda")
        model.to.assert_called_once_with("cuda")
        model.to.return_value.eval.assert_called_once_with()
        model.half.assert_not_called()

    def test_ben2_fallback_uses_fresh_model_from_selected_directory(self):
        self.assign.return_value = None
        model, _ = ben2_worker._load_model(None, str(self.file), "cpu")
        self.assign.assert_called_once_with(self.ben, self.file)
        self.ben.from_pretrained.assert_called_once_with(str(self.folder))
        self.assertIs(model, self.ben.from_pretrained.return_value)
        model.to.assert_called_once_with("cpu")

    def test_ben2_custom_configuration_or_constructor_uses_original_loader(self):
        for config in ('{"backbone":"custom"}', '{"torch_dtype":"float16"}', '{invalid'):
            with self.subTest(config=config):
                self.config.write_text(config, encoding="utf8")
                ben2_worker._load_model(None, str(self.file), "cpu")
        self.config.unlink()
        self.ben._hub_mixin_init_parameters["config"] = None
        ben2_worker._load_model(None, str(self.file), "cpu")
        self.assign.assert_not_called()
        self.assertEqual(self.ben.from_pretrained.call_count, 4)

    def test_ben2_renamed_checkpoint_cannot_select_standard_neighbor(self):
        custom = self.folder / "另选.safetensors"
        custom.write_bytes(b"custom")
        with patch.object(ben2_worker, "load_checkpoint") as exact:
            model, _ = ben2_worker._load_model(str(self.folder), str(custom), "cpu")
            self.assertIs(model, self.assign.return_value)
            self.assign.assert_called_once_with(self.ben, custom)
            exact.assert_not_called()
            self.assign.return_value = None
            ben2_worker._load_model(str(self.folder), str(custom), "cpu")
        exact.assert_called_once_with(self.ben.return_value, custom)
        self.ben.from_pretrained.assert_not_called()

    def test_ben2_invalid_file_does_not_trigger_compatibility_retry(self):
        self.assign.side_effect = OSError("unreadable checkpoint")
        with self.assertRaisesRegex(OSError, "unreadable checkpoint"):
            ben2_worker._load_model(None, str(self.file), "cpu")
        self.ben.from_pretrained.assert_not_called()

    def test_rmbg_directory_uses_native_loader_once(self):
        model, _ = rmbg2_worker._load_model(str(self.folder), None, "cpu")
        self.segment.from_pretrained.assert_called_once_with(
            str(self.folder), trust_remote_code=True, local_files_only=True)
        self.segment.from_config.assert_not_called()
        self.assertIs(model, self.segment.from_pretrained.return_value)

    def test_rmbg_local_failure_does_not_retry_or_fall_back_to_another_weight(self):
        (self.folder / "pytorch_model.bin").write_bytes(b"other")
        self.segment.from_pretrained.side_effect = ImportError("missing local dependency")
        with self.assertRaisesRegex(ImportError, "missing local dependency"):
            rmbg2_worker._load_model(None, str(self.file), "cpu")
        self.segment.from_pretrained.assert_called_once_with(
            str(self.folder), trust_remote_code=True, local_files_only=True, use_safetensors=True)
        self.segment.from_config.assert_not_called()
