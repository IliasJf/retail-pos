"""Every screen text used in the main window has French and Arabic versions."""
import ast
import glob
import unittest
from pathlib import Path

from pos.i18n import TRANSLATIONS

ROOT = Path(__file__).resolve().parents[1]


def screen_texts():
    keys = set()
    for path in [ROOT / "pos" / "main_window.py", *map(Path, glob.glob(str(ROOT / "pos" / "screens" / "*.py")))]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                args = []
                if node.func.attr == "t":
                    args = node.args[:1]
                elif node.func.attr == "_tt":
                    args = node.args[1:2]
                elif node.func.attr == "_new_table" and node.args and isinstance(node.args[0], ast.List):
                    args = node.args[0].elts
                keys.update(a.value for a in args if isinstance(a, ast.Constant) and isinstance(a.value, str))
    for name in ("dialogs.py", "camera.py", "auth.py"):
        for node in ast.walk(ast.parse((ROOT / "pos" / name).read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_t"
                    and node.args and isinstance(node.args[0], ast.Constant)):
                keys.add(node.args[0].value)
    return keys


class TranslationCoverageTests(unittest.TestCase):
    def test_all_screen_texts_are_translated(self):
        keys = screen_texts()
        self.assertGreater(len(keys), 200)
        for language in ("fr", "ar"):
            missing = sorted(k for k in keys if k not in TRANSLATIONS[language])
            self.assertEqual(missing, [], language)
