import contextlib
import importlib.util
import io
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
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

    def test_null_focus_requires_resumed_activity_and_owned_ui(self):
        activities = "topResumedActivity=ActivityRecord{123 u0 app.drivelink.cast/.MainActivity t42}"
        def root(packages):
            xml = ET.Element("hierarchy")
            for package in packages:
                ET.SubElement(xml, "node", {"package": package})
            return xml
        with patch.object(validation, "current_focus", return_value="mCurrentFocus=null"), \
             patch.object(validation, "shell", return_value=activities), \
             patch.object(validation, "ui_dump", return_value=root([validation.PKG])):
            self.assertTrue(validation.foreground_verified())
        with patch.object(validation, "current_focus", return_value="mCurrentFocus=null"), \
             patch.object(validation, "shell", return_value=activities), \
             patch.object(validation, "ui_dump", return_value=root([validation.PKG, "com.android.settings"])):
            self.assertFalse(validation.foreground_verified())
        with patch.object(validation, "current_focus", return_value="mCurrentFocus=null"), \
             patch.object(validation, "shell", return_value="topResumedActivity=com.android.launcher/.Home"), \
             patch.object(validation, "ui_dump", return_value=root([validation.PKG])):
            self.assertFalse(validation.foreground_verified())

    def test_separate_failure_evidence(self):
        self.assertEqual(validation.classify_failure(False, "com.android.permissioncontroller", {}), ["activity launch failure", "system permission dialog"])
        self.assertEqual(validation.classify_failure(True, "MediaProjection", {}), ["MediaProjection selector"])
        self.assertEqual(validation.classify_failure(True, "com.android.systemui", {}, "Start recording or casting"), ["MediaProjection selector"])
        self.assertIn("crash evidence", validation.classify_failure(True, "", {"crash": "FATAL EXCEPTION\nProcess: app.drivelink.cast"}))
        self.assertIn("ANR evidence", validation.classify_failure(True, "", {"events": "am_anr: app.drivelink.cast"}))
        self.assertEqual(validation.classify_failure(True, "launcher", {}), ["no classified failure evidence"])

    def test_projection_consent_selects_full_screen_before_start(self):
        def tree(labels):
            root = ET.Element("hierarchy")
            for i, label in enumerate(labels):
                ET.SubElement(root, "node", {"text": label, "bounds": f"[{i * 10},0][{i * 10 + 8},8]"})
            return root
        def chosen(labels, focus="com.android.systemui", allow_menu=False):
            with patch.object(validation, "ui_dump", return_value=tree(labels)), \
                 patch.object(validation, "current_focus", return_value=focus), \
                 patch.object(validation, "tap_bounds") as tap, \
                 patch.object(validation.time, "sleep"):
                self.assertTrue(validation.handle_projection_consent(allow_menu=allow_menu))
                return tap.call_args.args[0]
        title = "Start recording or casting with DriveLink Cast?"
        self.assertEqual(chosen([title, "A single app", "Start"]), (10, 0, 18, 8))
        self.assertEqual(chosen(["A single app", "Entire screen"], focus="PopupWindow:abc", allow_menu=True), (10, 0, 18, 8))
        self.assertEqual(chosen([title, "Entire screen", "Start"]), (20, 0, 28, 8))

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
