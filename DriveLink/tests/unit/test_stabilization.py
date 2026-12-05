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
release = load("verify_release", ROOT / "tests/verify_release.py")
instrumentation = load("instrumentation_diagnostics", ROOT / "tests/android_instrumentation_diagnostics.py")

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

    def test_force_stop_requires_pidof_no_process_not_adb_error(self):
        self.assertTrue(validation.process_absent(subprocess.CompletedProcess([], 1, "", "")))
        self.assertFalse(validation.process_absent(subprocess.CompletedProcess([], 0, "1234", "")))
        self.assertFalse(validation.process_absent(subprocess.CompletedProcess([], 1, "", "device offline")))
        self.assertFalse(validation.process_absent(subprocess.CompletedProcess([], 0, "", "")))

    def test_projection_evidence_needs_fullscreen_and_active_owned_projection(self):
        saved = validation.projection_events[:]
        try:
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp)
                active = subprocess.CompletedProcess([], 0, "Media Projection: \n(app.drivelink.cast, uid=10123): TYPE_SCREEN_CAPTURE\n", "")
                with patch.object(validation, "adb", return_value=active):
                    start = len(validation.projection_events)
                    self.assertFalse(validation.projection_verified(target, "pairing", start))
                    validation.projection_events.append({"event": "confirm_full_screen", "label": "Start", "ui": "<hierarchy/>"})
                    self.assertTrue(validation.projection_verified(target, "pairing", start))
                    self.assertIn("uid=10123", (target / "pairing-media-projection.txt").read_text())
                with patch.object(validation, "adb", return_value=subprocess.CompletedProcess([], 0, "Media Projection: null", "")):
                    self.assertFalse(validation.projection_verified(target, "pairing", start))
        finally:
            validation.projection_events[:] = saved

    def test_unknown_projection_choice_never_taps_start(self):
        root = ET.fromstring('<hierarchy><node text="Start recording or casting" bounds="[0,0][8,8]"/><node text="Start" bounds="[10,0][18,8]"/></hierarchy>')
        with patch.object(validation, "ui_dump", return_value=root), \
             patch.object(validation, "current_focus", return_value="com.android.systemui"), \
             patch.object(validation, "tap_bounds") as tap:
            self.assertFalse(validation.handle_projection_consent())
            tap.assert_not_called()

    def test_identity_is_extracted_only_from_verified_sender_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sim.log"
            identity = "A" * 64
            path.write_text(f"DEVICE_IDENTITY verified: fingerprint={identity} trusted=true\nDEVICE_IDENTITY verification failed\n")
            self.assertEqual(validation.verified_identities(path), [identity])

    def test_start_failure_persists_complete_streams_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.object(validation, "adb", return_value=subprocess.CompletedProcess([], 7, "full stdout", "full stderr")):
            with contextlib.redirect_stdout(io.StringIO()):
                result = validation.run_start_with_evidence(Path(tmp), 2)
            self.assertEqual(result.returncode, 7)
            evidence = (Path(tmp) / "kill-relaunch-2-start.txt").read_text()
            self.assertIn("exit=7\nstdout:\nfull stdout\nstderr:\nfull stderr", evidence)

    def test_simulator_approval_requires_current_pairing_token(self):
        from unittest.mock import MagicMock
        response = MagicMock()
        response.__enter__.return_value.status = 204
        with patch("urllib.request.urlopen", return_value=response) as urlopen:
            self.assertFalse(validation.approve_simulator_pairing({"state": "waiting", "approvalToken": "a" * 64}))
            self.assertFalse(validation.approve_simulator_pairing({"state": "pairing", "approvalToken": "invalid"}))
            urlopen.assert_not_called()
            self.assertTrue(validation.approve_simulator_pairing({"state": "pairing", "approvalToken": "a" * 64}))
            req = urlopen.call_args.args[0]
            self.assertEqual(req.method, "POST")
            self.assertEqual(json.loads(req.data), {"token": "a" * 64})
            self.assertEqual(req.get_header("Origin"), "http://127.0.0.1:47812")

    def test_android_instrumentation_diagnostics_keeps_failure_details(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "report.xml").write_text('<testsuite><testcase classname="C" name="reject"><failure message="bad key">stack detail</failure></testcase></testsuite>')
            old = sys.argv
            try:
                sys.argv = ["diagnostics", str(root / "no.log"), str(root)]
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    instrumentation.main()
                self.assertIn("C.reject: bad key", out.getvalue())
                self.assertIn("stack detail", out.getvalue())
            finally:
                sys.argv = old

    def test_java_type_is_resolved_for_kotlin_imports_without_masking_missing_types(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "android/app/src/main/java/app/drivelink/cast"
            source.mkdir(parents=True)
            (source / "Provided.java").write_text("package app.drivelink.cast;\npublic final class Provided {}\n")
            consumer = source / "Consumer.kt"
            consumer.write_text("package app.drivelink.cast\nimport app.drivelink.cast.Provided\nimport app.drivelink.cast.Missing\n")
            saved_fails, saved_notes = release.FAILS[:], release.NOTES[:]
            try:
                release.FAILS.clear(); release.NOTES.clear()
                with patch.object(release, "ROOT", root):
                    release.check_kotlin_imports()
                self.assertEqual(len(release.FAILS), 1)
                self.assertIn("Missing", release.FAILS[0])
            finally:
                release.FAILS[:] = saved_fails
                release.NOTES[:] = saved_notes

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
