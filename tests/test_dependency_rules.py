"""检查桌面端 Python 代码的导入边界及服务数据类型的标准库依赖。"""
import ast
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_OR_UI = {"ui", "legacy", "PySide2", "PySide6", "PyQt5", "PyQt6", "shiboken6"}


def imported_roots(path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module.split(".")[0])
    return roots


class TestDependencyDirection(unittest.TestCase):
    def test_desktop_python_code_is_independent_of_the_archive(self):
        paths = [ROOT / "config.py"]
        for folder in ("core", "services", "engine", "tools", "tests"):
            paths.extend((ROOT / folder).rglob("*.py"))
        for path in paths:
            with self.subTest(file=path.relative_to(ROOT)):
                self.assertFalse(imported_roots(path) & ARCHIVE_OR_UI)

    def test_service_data_types_only_use_the_standard_library(self):
        for path in (ROOT / "services/contracts").glob("*.py"):
            with self.subTest(file=path.name):
                self.assertEqual(imported_roots(path) - sys.stdlib_module_names, set())

    def test_desktop_requirements_exclude_window_bindings(self):
        dependencies = (ROOT / "requirements.txt").read_text(encoding="utf-8").lower()
        for name in ("pyside", "pyqt", "shiboken"):
            self.assertNotIn(name, dependencies)
