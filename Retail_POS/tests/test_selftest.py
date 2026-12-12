"""The packaged-app self-test runs and passes from source."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class SelfTestTests(unittest.TestCase):
    def test_self_test_passes(self):
        try:
            import PySide6, barcode, cv2  # noqa: F401
        except ImportError as exc:
            self.skipTest(f"needs the full requirements: {exc}")
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "report.txt"
            env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
            result = subprocess.run([sys.executable, str(ROOT / "main.py"), "--self-test", str(report)],
                                    env=env, capture_output=True, timeout=180)
            text = report.read_text(encoding="utf-8")
            self.assertEqual(result.returncode, 0, text)
            self.assertIn("RESULT: 10 passed, 0 failed, 0 skipped", text)


if __name__ == "__main__":
    unittest.main()
