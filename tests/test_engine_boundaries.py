"""静态检查领域代码的依赖方向，不导入待检查模块。"""
import ast
import sys
import unittest
from importlib.util import resolve_name
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = ROOT / "engine" / "domain"


def _dependencies(source: str, package: str):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for name in node.names:
                yield node.lineno, name.name
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level + (node.module or "")
            try:
                module = resolve_name(prefix, package)
            except ImportError:
                # 例如 from ... import ui 已超出 engine.domain 的包根。
                yield node.lineno, prefix
                continue
            for name in node.names:
                yield node.lineno, f"{module}.{name.name}"


def _violations(source: str, package: str):
    for line, name in _dependencies(source, package):
        if name == "engine.domain" or name.startswith("engine.domain."):
            continue
        root = name.partition(".")[0]
        if root not in sys.stdlib_module_names or root in {
            "asyncio", "concurrent", "multiprocessing", "os", "subprocess", "tkinter",
        }:
            yield f"{line} {name}"


class DomainBoundaryTests(unittest.TestCase):
    def test_domain_imports_are_independent_of_platform_and_adapters(self):
        modules = sorted(DOMAIN.rglob("*.py"))
        self.assertTrue(modules, "未找到 engine/domain 源文件")
        errors = []
        for file in modules:
            relative = file.relative_to(ROOT)
            package = ".".join(relative.parent.parts)
            for item in _violations(file.read_text(encoding="utf-8"), package):
                errors.append(f"{relative}:{item}")
        self.assertEqual(errors, [])

    def test_rejects_absolute_relative_and_local_imports(self):
        for source in (
            "from PySide6.QtCore import Signal",
            "import typing, numpy as np",
            "from PIL import Image",
            "from ui.shell import MainWindow",
            "from core import worker",
            "from services.features import catalog",
            "from engine import adapters as a",
            "from engine.interfaces import protocol",
            "from ..application import output_plan",
            "from .. import adapters as fs",
            "from ... import ui",
            "def execute():\n    from ..adapters.output_files import file_stamp",
            "import subprocess as sp",
            "from multiprocessing import Process",
            "from concurrent.futures import ProcessPoolExecutor",
        ):
            with self.subTest(source=source):
                self.assertTrue(list(_violations(source, "engine.domain")))
        nested = "from ...adapters import output_files"
        self.assertTrue(list(_violations(nested, "engine.domain.layout")))

    def test_permits_nested_domain_imports(self):
        source = """
from dataclasses import dataclass
from collections.abc import Mapping
from engine.domain.output import OutputTarget
from .. import batch
from . import sizes as geometry
"""
        self.assertEqual(list(_violations(source, "engine.domain.layout")), [])
