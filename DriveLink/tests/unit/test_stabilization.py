import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

validation = load("device_validation", ROOT / "tools/device_validation.py")
swift = load("swift_coverage", ROOT / "tests/swift_coverage_summary.py")

class StabilizationTests(unittest.TestCase):
    def test_start_requires_ok_correct_activity_and_zero_exit(self):
        def proc(out, code=0):
            return subprocess.CompletedProcess([], code, out, "")
        good = "Status: ok\nActivity: app.drivelink.cast/.MainActivity\n"
        self.assertTrue(validation.launch_succeeded(proc(good)))
        self.assertFalse(validation.launch_succeeded(proc(good, 1)))
        self.assertFalse(validation.launch_succeeded(proc("Status: error\n")))
        self.assertFalse(validation.launch_succeeded(proc(good.replace(".MainActivity", ".Settings"))))

    def test_foreground_must_be_actual_main_activity(self):
        self.assertTrue(validation.is_expected_focus("mCurrentFocus=Window{a u0 app.drivelink.cast/app.drivelink.cast.MainActivity}"))
        self.assertFalse(validation.is_expected_focus("mCurrentFocus=Window{a u0 com.android.settings/.Settings}"))
        self.assertFalse(validation.is_expected_focus("mFocusedApp=app.drivelink.cast/.MainActivity"))
        self.assertFalse(validation.is_expected_focus("mCurrentFocus=Window{a u0 app.drivelink.cast/.Settings}"))

    def test_separate_failure_evidence(self):
        self.assertEqual(validation.classify_failure(False, "com.android.permissioncontroller", {}), ["activity launch failure", "system permission dialog"])
        self.assertEqual(validation.classify_failure(True, "MediaProjection", {}), ["MediaProjection selector"])
        self.assertEqual(validation.classify_failure(True, "com.android.systemui", {}, "Start recording or casting"), ["MediaProjection selector"])
        self.assertIn("crash evidence", validation.classify_failure(True, "", {"crash": "FATAL EXCEPTION\nProcess: app.drivelink.cast"}))
        self.assertIn("ANR evidence", validation.classify_failure(True, "", {"events": "am_anr: app.drivelink.cast"}))
        self.assertEqual(validation.classify_failure(True, "launcher", {}), ["no classified failure evidence"])

    def test_swift_llvm_cov_schema_and_empty(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "coverage.json"
            for count, expected in [(10, 0), (0, 1)]:
                path.write_text(json.dumps({"data": [{"totals": {"lines": {"count": count, "covered": count // 2, "percent": 50.0}}}]}))
                old = sys.argv
                try:
                    sys.argv = ["summary", str(path)]
                    with contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(swift.main(), expected)
                finally:
                    sys.argv = old

if __name__ == "__main__":
    unittest.main()
