#!/usr/bin/env python3
"""Phase 3A — emulator device validation for the DriveLink phone app.

Runs against a booted Android emulator with the debug APK installed and the
Go BYD simulator running on the host. Phases (each recorded PASS/FAIL):

  1. install       — adb install, package present
  2. launch        — MainActivity resumes
  3. lifecycle     — background (HOME) + foreground, same process survives
  4. permissions   — runtime permissions granted and visible in dumpsys
  5. network-idle  — wifi off/on while idle: process survives, connectivity returns
  6. pairing-e2e   — manual IP connect to the simulator, dialog PIN must equal
                     the simulator's PIN, Trust Vehicle accepted, simulator
                     reaches streaming (SESSION_START)
  7. network-drop  — wifi off/on while connected: process survives the drop
  8. kill-relaunch — force-stop + cold start works

Physical-device execution is out of scope here and is documented separately.

Usage:
  device_validation.py --apk <path> --simulator <path> --workdir <dir>

Exit code 0 only when every phase passes.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path

PKG = "app.drivelink.cast"
ACTIVITY = f"{PKG}/.MainActivity"

# Bilingual UI strings (emulator locale may be en or ar).
T_MANUAL_IP = ("Connect by IP", "اتصال بـ IP")
T_IP_DIALOG = ("Connect by IP", "الاتصال برقم IP")
T_FIELD_HINT = ("192.168.43.1",)
T_CONNECT = ("Connect", "ربط الآن")
T_PAIRING_TITLE = ("Verify Secure Pairing", "تأكيد الاقتران الآمن")
T_TRUST = ("Trust Vehicle", "تأكيد وحفظ")
T_HOME_READY = ("Connect by IP", "اتصال بـ IP")
T_SETTINGS_NAV = ("الإعدادات", "Settings")
T_MANUAL_SETTINGS = ("إدخال عنوان IP يدوياً", "Connect Manually by IP")

ALLOW_BUTTONS = (
    "While using the app",
    "Allow only while using the app",
    "Only this time",
    "Allow",
    "السماح أثناء استخدام التطبيق",
    "السماح فقط أثناء استخدام التطبيق",
    "السماح",
)

# Never tap these even when they contain an ALLOW_BUTTONS substring
# (e.g. "Don't allow" contains "Allow").
DENY_MARKERS = ("don't allow", "dont allow", "deny", "لا تسمح", "رفض", "منع")

# Dangerous runtime permissions the app may request (subject to the merged
# manifest and maxSdkVersion on the executing device).
RUNTIME_PERMISSION_CANDIDATES = (
    "android.permission.ACCESS_FINE_LOCATION",
    "android.permission.ACCESS_COARSE_LOCATION",
    "android.permission.NEARBY_WIFI_DEVICES",
    "android.permission.POST_NOTIFICATIONS",
    "android.permission.RECORD_AUDIO",
)

results: list[dict] = []
# Recorded SystemUI decisions; XML is persisted with the device evidence.
projection_events: list[dict] = []


def adb(*args: str, timeout: int = 30, check: bool = False) -> subprocess.CompletedProcess:
    cmd = ["adb", *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=check)


def shell(*args: str, timeout: int = 30) -> str:
    return adb("shell", *args, timeout=timeout).stdout.strip()


def record(phase: str, ok: bool, detail: str) -> bool:
    results.append({"phase": phase, "ok": ok, "detail": detail})
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {phase}: {detail}")
    # GitHub limits annotations per step. Reserve success annotations for the
    # requested regression phases and all five relaunch attempts; retain every
    # phase in the JSON/Markdown artifacts and emit every failure as an error.
    important = phase in ("pairing-e2e", "reconnect-e2e", "network-drop", "network-recovery", "kill-relaunch") or phase.startswith("kill-relaunch-attempt-")
    if ok and important:
        print(f"::notice title=device-validation {phase}::PASS — {detail}")
    elif not ok:
        print(f"::error title=device-validation {phase}::FAIL — {detail}")
    return ok


def ui_dump(retries: int = 3) -> ET.Element | None:
    for _ in range(retries):
        adb("shell", "uiautomator", "dump", "/sdcard/ui.xml")
        proc = adb("shell", "cat", "/sdcard/ui.xml")
        out = proc.stdout.strip()
        if out.startswith("<?xml") or "<hierarchy" in out:
            try:
                return ET.fromstring(out)
            except ET.ParseError:
                pass
        time.sleep(1)
    return None


def node_bounds(node: ET.Element) -> tuple[int, int, int, int] | None:
    m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if not m:
        return None
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def find_node(root: ET.Element, texts: tuple[str, ...]) -> ET.Element | None:
    """Smallest-area node whose text/content-desc equals or contains any variant."""
    best: ET.Element | None = None
    best_area = None
    for n in root.iter("node"):
        haystack = (n.get("text") or "") + " " + (n.get("content-desc") or "")
        haystack = haystack.strip()
        if not haystack:
            continue
        for t in texts:
            if haystack == t or t in haystack:
                b = node_bounds(n)
                if not b:
                    continue
                area = (b[2] - b[0]) * (b[3] - b[1])
                if best_area is None or area < best_area:
                    best, best_area = n, area
                break
    return best


def find_pin_node(root: ET.Element) -> str | None:
    for n in root.iter("node"):
        t = (n.get("text") or "").strip()
        if re.fullmatch(r"\d{6}", t):
            return t
    return None


def tap_bounds(b: tuple[int, int, int, int]) -> None:
    x = (b[0] + b[2]) // 2
    y = (b[1] + b[3]) // 2
    shell("input", "tap", str(x), str(y))


def tap_text(texts: tuple[str, ...], timeout: float = 15.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        root = ui_dump()
        if root is not None:
            node = find_node(root, texts)
            if node is not None:
                b = node_bounds(node)
                if b:
                    tap_bounds(b)
                    time.sleep(0.6)
                    return True
        time.sleep(1)
    return False


def current_focus() -> str:
    proc = adb("shell", "dumpsys", "window")
    for line in proc.stdout.splitlines():
        if "mCurrentFocus" in line:
            return line.strip()
    return ""


def app_in_foreground() -> bool:
    return PKG in current_focus()


def app_pid() -> str:
    return shell("pidof", PKG)


def crash_evidence() -> str:
    """FATAL EXCEPTION lines from the dedicated crash logcat buffer."""
    out = shell("logcat", "-d", "-b", "crash", "-t", "80") or ""
    lines = [ln for ln in out.splitlines() if ln.strip()][:40]
    return " | ".join(lines[-25:]) if lines else "crash buffer empty"


def process_death_evidence() -> str:
    """am_anr/am_crash/am_kill lines from the events buffer (why the process
    is not running — invisible in the crash buffer for ANR/system kills)."""
    out = shell("logcat", "-d", "-b", "events", "-t", "500") or ""
    keys = ("am_anr", "am_crash", "am_kill", "am_proc_died", "am_low_memory")
    lines = [ln for ln in out.splitlines() if any(k in ln for k in keys)]
    return " | ".join(lines[-8:]) if lines else "no death events"


APP_ERROR_TITLE_MARKERS = (
    "keeps stopping",
    "isn\'t responding",
    "isn’t responding",
    "مستمر في التوقف",
    "لا يستجيب",
)
APP_ERROR_OPEN_LABELS = ("Open app again", "إعادة فتح التطبيق", "إعادة الفتح")
APP_ERROR_CLOSE_LABELS = ("Close app", "إغلاق", "إغلاق التطبيق")


def handle_app_error_dialog() -> bool:
    """Detect the system 'app keeps stopping / not responding' dialog and
    either relaunch or dismiss it. Returns True when a dialog was handled."""
    root = ui_dump()
    if root is None:
        return False
    blob = " ".join(
        ((n.get("text") or "") + " " + (n.get("content-desc") or "")).strip()
        for n in root.iter("node")
    )
    if not any(m in blob for m in APP_ERROR_TITLE_MARKERS):
        return False
    for labels in (APP_ERROR_OPEN_LABELS, APP_ERROR_CLOSE_LABELS):
        for label in labels:
            for n in root.iter("node"):
                t = (n.get("text") or "").strip()
                if t == label:
                    b = node_bounds(n)
                    if b:
                        print(f"app error dialog: tapping {label!r}", flush=True)
                        tap_bounds(b)
                        time.sleep(1.5)
                        return True
    return False


def wait_for(predicate, timeout: float, interval: float = 1.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return False


def find_allow_button(root: ET.Element) -> ET.Element | None:
    """Permission-dialog allow button: exact label wins, deny labels rejected."""
    exact: ET.Element | None = None
    contain: ET.Element | None = None
    for n in root.iter("node"):
        for attr in ("text", "content-desc"):
            val = (n.get(attr) or "").strip()
            if not val:
                continue
            low = val.lower()
            if any(d in low for d in DENY_MARKERS):
                continue
            if any(low == a.lower() for a in ALLOW_BUTTONS):
                return n
            if contain is None and any(a.lower() in low for a in ALLOW_BUTTONS):
                contain = n
    return exact or contain


CONSENT_TITLE_MARKERS = (
    "recording or casting",
    "التسجيل أو مشاركة",
    "التسجيل أو البث",
)
CONSENT_START_LABELS = ("Start", "بدء", "ابدأ")


def handle_projection_consent(allow_menu: bool = False) -> bool:
    """Dismiss the Android 14+ media-projection consent the app raises when it
    (re)starts casting without a fresh user gesture (e.g. trusted auto-reconnect).
    Only taps an EXACT 'Start' label while a casting-consent title is visible."""
    root = ui_dump()
    if root is None:
        return False
    blob = " ".join(
        ((n.get("text") or "") + " " + (n.get("content-desc") or "")).strip()
        for n in root.iter("node")
    )
    known_menu = (allow_menu and "popupwindow" in current_focus().lower()
                  and any(x in blob for x in ("A single app", "تطبيق واحد"))
                  and any(x in blob for x in ("Entire screen", "Your entire screen", "كل الشاشة", "شاشتك كاملة")))
    if not any(m in blob for m in CONSENT_TITLE_MARKERS) and not known_menu:
        return False
    # On Android 14/15 the default choice can be "A single app". Tapping
    # Start in that mode opens a separate app picker which can outlive the
    # process. Choose the explicit full-screen option before confirming.
    choices = ("Entire screen", "Your entire screen", "كل الشاشة", "شاشتك كاملة")
    single = ("A single app", "تطبيق واحد")
    nodes = list(root.iter("node"))
    labels = {(n.get("text") or "").strip() for n in nodes}
    # Expanded menu: choose full screen. Collapsed single-app mode: open it.
    # Collapsed full-screen mode: confirm instead of reopening the menu.
    if labels.intersection(choices) and labels.intersection(single):
        wanted = choices
    elif labels.intersection(single):
        wanted = single
    elif labels.intersection(CONSENT_START_LABELS) and labels.intersection(choices):
        wanted = CONSENT_START_LABELS
    else:
        wanted = choices
    for n in nodes:
        if (n.get("text") or "").strip() in wanted:
            b = node_bounds(n)
            if b:
                event = ("confirm_full_screen" if wanted == CONSENT_START_LABELS
                         else "select_full_screen" if wanted == choices
                         else "open_screen_choice")
                projection_events.append({"event": event, "label": (n.get("text") or "").strip(),
                                          "ui": ET.tostring(root, encoding="unicode")})
                tap_bounds(b)
                time.sleep(1)
                return True
    return False


PROJECTION_AFFIRMATIVE_LABELS = (
    "Entire screen", "Your entire screen", "كل الشاشة", "شاشتك كاملة",
)


def handle_projection_selector(workdir: Path) -> bool:
    """Tap a known affirmative control on Android's MediaProjection app
    selector. Persists the selector UI to the workdir for diagnosis."""
    focus = current_focus()
    if "mediaprojection" not in focus.lower():
        return False
    root = ui_dump()
    if root is None:
        return False
    (workdir / "projection-selector-ui.xml").write_text(
        ET.tostring(root, encoding="unicode")
    )
    for label in PROJECTION_AFFIRMATIVE_LABELS:
        for n in root.iter("node"):
            t = (n.get("text") or "").strip()
            if t == label:
                b = node_bounds(n)
                if b:
                    print(f"projection selector: tapping {label!r}", flush=True)
                    tap_bounds(b)
                    time.sleep(1.2)
                    return True
    # An unknown selector is evidence, not permission to cancel a capture.
    print("projection selector: no known control; left untouched", flush=True)
    return False


def handle_permission_dialogs(max_dialogs: int = 8) -> int:
    """Tap the allow button on any visible runtime-permission dialog, then
    dismiss a projection consent if one is up."""
    handled = 0
    for _ in range(max_dialogs):
        root = ui_dump()
        if root is None:
            break
        node = find_allow_button(root)
        if node is None:
            if handle_projection_consent():
                handled += 1
                continue
            break
        b = node_bounds(node)
        if b is None:
            break
        tap_bounds(b)
        handled += 1
        time.sleep(1)
    return handled



def settle_system_dialogs(workdir: Path, timeout: float = 45) -> bool:
    """Only act on identified Android dialogs; never dismiss unknown windows."""
    deadline = time.time() + timeout
    stable_since = None
    projection_active = False
    while time.time() < deadline:
        focus = current_focus().lower()
        if foreground_verified() and app_pid():
            stable_since = stable_since or time.time()
            if time.time() - stable_since >= 3:
                return True
            time.sleep(1)
            continue
        stable_since = None
        if "permissioncontroller" in focus or "packageinstaller" in focus:
            handle_permission_dialogs()
        elif "systemui" in focus or "mediaprojection" in focus:
            handled = handle_projection_consent()
            projection_active = projection_active or handled
            if not handled:
                handle_projection_selector(workdir)
        elif "popupwindow" in focus and projection_active:
            handle_projection_consent(allow_menu=True)
        time.sleep(1)
    return False


def requested_runtime_permissions() -> set[str]:
    """Permissions actually recorded for this package on the executing device."""
    dump = adb("shell", "dumpsys", "package", PKG).stdout
    block = re.search(r"requested permissions:(.*?)install permissions:", dump, re.S)
    if not block:
        return set()
    return set(re.findall(r"(android\.permission\.[A-Za-z_0-9]+)", block.group(1)))


def pregrant_runtime_permissions() -> dict[str, bool]:
    """pm-grant every declared candidate so launch is never blocked by the
    GrantPermissionsActivity. Returns granted flags for requested permissions."""
    granted: dict[str, bool] = {}
    for perm in RUNTIME_PERMISSION_CANDIDATES:
        if perm not in requested_runtime_permissions():
            continue
        g = adb("shell", "pm", "grant", PKG, perm)
        granted[perm] = g.returncode == 0
    return granted


def sim_status(workdir: Path) -> dict:
    import urllib.request

    with urllib.request.urlopen("http://127.0.0.1:47812/api/status", timeout=3) as r:
        return json.loads(r.read().decode())


def approve_simulator_pairing(status: dict) -> bool:
    """Explicit receiver approval, only after the harness compared both PINs."""
    import urllib.request
    token = status.get("approvalToken")
    if status.get("state") != "pairing" or not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{64}", token):
        return False
    request = urllib.request.Request(
        "http://127.0.0.1:47812/api/approve",
        data=json.dumps({"token": token}).encode(),
        headers={"Content-Type": "application/json", "Origin": "http://127.0.0.1:47812"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=3) as response:
            return response.status == 204
    except (OSError, ValueError):
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apk", required=True)
    ap.add_argument("--simulator", required=True)
    ap.add_argument("--workdir", required=True)
    args = ap.parse_args()

    workdir = Path(args.workdir)
    workdir.mkdir(parents=True, exist_ok=True)
    all_ok = True

    # ---- wait for boot ---------------------------------------------------
    if not wait_for(
        lambda: adb("shell", "getprop", "sys.boot_completed").stdout.strip() == "1",
        timeout=300,
        interval=3,
    ):
        record("boot", False, "sys.boot_completed never became 1")
        return finish(workdir)
    record("boot", True, "emulator booted")
    # Keep the screen on for the whole run — an auto-off screen parks focus on
    # systemui/lockscreen and breaks the later lifecycle checks.
    shell("svc", "power", "stayon", "true")

    # ---- phase 1: install ----------------------------------------------
    proc = adb("install", "-r", "-t", args.apk, timeout=180)
    installed = f"Success" in proc.stdout or f"Success" in proc.stderr
    pkgs = shell("pm", "list", "packages", PKG)
    ok = installed and PKG in pkgs
    all_ok &= record("install", ok, f"install={'success' if installed else 'failure'}; {pkgs or 'package missing'}")
    if not ok:
        return finish(workdir)
    pre = pregrant_runtime_permissions()
    print(f"pre-grant before launch: {pre}", flush=True)

    # ---- phase 2: launch -------------------------------------------------
    shell("am", "force-stop", PKG)
    adb("shell", "am", "start", "-n", ACTIVITY)
    time.sleep(3)
    handle_permission_dialogs()
    ok = wait_for(app_in_foreground, timeout=20, interval=1)
    all_ok &= record("launch", ok, f"focus={current_focus()[:160]}")

    # ---- phase 3: lifecycle (background/foreground, same pid) -----------
    pid_before = app_pid()
    shell("input", "keyevent", "HOME")
    time.sleep(2)
    backgrounded = PKG not in current_focus()
    adb("shell", "am", "start", "-n", ACTIVITY)
    time.sleep(2)
    handle_permission_dialogs()
    foregrounded = app_in_foreground()
    pid_after = app_pid()
    ok = backgrounded and foregrounded and pid_before and pid_before == pid_after
    all_ok &= record(
        "lifecycle",
        ok,
        f"backgrounded={backgrounded} foregrounded={foregrounded} pid {pid_before}->{pid_after}",
    )

    # ---- phase 4: permissions -------------------------------------------
    # Only permissions the package actually requests on THIS SDK count;
    # maxSdkVersion-stripped ones (e.g. location on API 35) are recorded as
    # not-requested instead of failures.
    requested = requested_runtime_permissions()
    granted = pregrant_runtime_permissions()
    dump = adb("shell", "dumpsys", "package", PKG).stdout
    verified: dict[str, bool] = {}
    for perm in granted:
        m = re.search(re.escape(perm) + r":[^\n]*granted=(true|false)", dump)
        verified[perm] = bool(m and m.group(1) == "true")
    not_granted = [p for p, v in verified.items() if not v]
    skipped = [p for p in RUNTIME_PERMISSION_CANDIDATES if p not in requested]
    ok = bool(verified) and not not_granted
    all_ok &= record(
        "permissions",
        ok,
        f"granted={sum(verified.values())}/{len(verified)}"
        + (f"; NOT granted: {', '.join(not_granted)}" if not_granted else "")
        + (f"; not requested on this SDK: {', '.join(skipped)}" if skipped else ""),
    )

    # ---- phase 5: network interruption while idle ------------------------
    shell("svc", "wifi", "disable")
    time.sleep(4)
    alive_off = bool(app_pid())
    shell("svc", "wifi", "enable")
    time.sleep(6)
    alive_on = bool(app_pid())
    ping_ok = "100% packet loss" not in adb("shell", "ping", "-c", "2", "10.0.2.2").stdout
    ok = alive_off and alive_on and ping_ok
    all_ok &= record(
        "network-idle",
        ok,
        f"alive_off={alive_off} alive_on={alive_on} host_ping_ok={ping_ok}",
    )

    # ---- phase 6: pairing E2E against the Go simulator -------------------
    all_ok &= pairing_e2e(args.simulator, workdir)

    # The simulator stays alive through network-drop and all relaunch cycles.
    # A skipped dependent phase is a failure, never a pass.
    for phase in ("reconnect-e2e", "network-drop", "kill-relaunch"):
        if not any(r["phase"] == phase for r in results):
            all_ok &= record(phase, False, "BLOCKED: preceding pairing or reconnect failed")

    return finish(workdir, success=all_ok)


def open_manual_ip_dialog(workdir: Path) -> tuple[bool, str]:
    """Open BydManualIpDialog from home (scroll to reveal) or Settings.

    Returns (ok, detail). On failure the visible UI texts are persisted to
    the workdir artifact for post-mortem.
    """
    if not app_in_foreground():
        return False, f"app not foreground before opener (focus={current_focus()[:140]})"
    opened = tap_text(T_MANUAL_IP, timeout=6)
    if not opened:
        for _ in range(5):
            if not app_in_foreground():
                return False, f"app lost focus while scrolling (focus={current_focus()[:140]})"
            shell("input", "swipe", "240", "640", "240", "200", "300")
            time.sleep(1)
            if tap_text(T_MANUAL_IP, timeout=3):
                opened = True
                break
    if not opened and app_in_foreground() and tap_text(T_SETTINGS_NAV, timeout=6):
        for _ in range(4):
            if not app_in_foreground():
                return False, f"app lost focus in settings (focus={current_focus()[:140]})"
            if tap_text(T_MANUAL_SETTINGS, timeout=3):
                opened = True
                break
            shell("input", "swipe", "240", "640", "240", "200", "300")
            time.sleep(1)
    if not opened:
        root = ui_dump()
        if root is not None:
            (workdir / "pairing-home-ui.xml").write_text(
                ET.tostring(root, encoding="unicode")
            )
        texts: list[str] = []
        if root is not None:
            for n in root.iter("node"):
                t = (n.get("text") or "").strip() or (n.get("content-desc") or "").strip()
                if t:
                    texts.append(t)
        return False, (
            "manual-IP entry not found"
            + ("" if root is not None else "; uiautomator dump FAILED")
            + f"; visible={texts[:30]}"
        )
    if not wait_for(
        lambda: (ui_dump() is not None and find_node(ui_dump(), T_IP_DIALOG) is not None),
        timeout=10,
        interval=1,
    ):
        return False, "manual-IP dialog did not appear"
    return True, "dialog open"


def run_pin_cycle(
    workdir: Path, sim_log: Path, label: str, session_starts: int
) -> tuple[bool, str]:
    """One full connect cycle: manual IP → PIN match → Trust → SESSION_START.

    `session_starts` is the cumulative count of SESSION_START audit lines the
    simulator log must show by the end of this cycle (1 for first pairing,
    2 for the reconnect cycle on the same simulator process).
    """
    # A trusted auto-reconnect re-requests screen capture first; walk through
    # whatever system projection UI this emulator shows, then re-check.
    for _ in range(10):
        focus = current_focus()
        if "mediaprojection" in focus.lower():
            handle_projection_selector(workdir)
            time.sleep(1)
            continue
        handle_permission_dialogs()
        break

    # A trusted auto-reconnect may already have brought the PIN dialog up;
    # otherwise open the manual-IP entry ourselves.
    root = ui_dump()
    auto_connected = (
        root is not None
        and find_node(root, T_PAIRING_TITLE) is not None
        and find_pin_node(root) is not None
    )
    if not auto_connected:
        # Dismiss any projection consent the relaunch raised first.
        for _ in range(6):
            if not handle_projection_consent():
                break
        ok, detail = open_manual_ip_dialog(workdir)
        if not ok:
            return False, detail

        # Type the host loopback alias (emulator -> host).
        root = ui_dump()
        field = find_node(root, T_FIELD_HINT) if root is not None else None
        field_bounds = node_bounds(field) if field is not None else None
        if field_bounds is None:
            return False, "IP text field not found"
        tap_bounds(field_bounds)
        time.sleep(0.5)
        shell("input", "text", "10.0.2.2")
        time.sleep(0.5)
        if not tap_text(T_CONNECT, timeout=8):
            return False, "Connect button not found"

    # Wait for the PIN dialog AND the simulator's PIN.
    pin_dialog: dict[str, str | None] = {"pin": None}

    def dialog_up() -> bool:
        r = ui_dump()
        if r is None:
            return False
        if find_node(r, T_PAIRING_TITLE) is None:
            return False
        pin_dialog["pin"] = find_pin_node(r)
        return pin_dialog["pin"] is not None

    if not wait_for(dialog_up, timeout=30, interval=1):
        return False, "PIN dialog did not appear (handshake failed?)"

    try:
        status = sim_status(workdir)
        sim_pin = status.get("pin")
    except Exception as exc:  # noqa: BLE001 — surfaced as failure detail
        return False, f"simulator status unavailable: {exc}"

    if not sim_pin or sim_pin != pin_dialog["pin"]:
        return False, "PIN mismatch between sender and receiver"
    print(f"[{label}] PIN verified on both sides", flush=True)

    if not approve_simulator_pairing(status):
        return False, "receiver approval failed or stale"
    if not tap_text(T_TRUST, timeout=8):
        return False, "Trust Vehicle button not found"

    # Simulator must record SESSION_START (audit) — and, for the first cycle,
    # reach the streaming state — after the phone's approval.
    def session_start_seen() -> bool:
        try:
            if sim_log.read_text(errors="ignore").count("SESSION_START") >= session_starts:
                return sim_status(workdir).get("state") == "streaming"
        except OSError:
            return False
        if session_starts == 1:
            try:
                return sim_status(workdir).get("state") == "streaming"
            except Exception:  # noqa: BLE001
                return False
        return False

    if not wait_for(session_start_seen, timeout=30, interval=1):
        state = "unknown"
        try:
            state = sim_status(workdir).get("state", "unknown")
        except Exception:  # noqa: BLE001
            pass
        return False, (
            f"SESSION_START #{session_starts} not observed (state={state})"
        )
    return True, (
        f"PIN matched ({'auto' if auto_connected else 'manual'} entry), receiver approved, "
        f"SESSION_START #{session_starts} observed"
    )


def pairing_e2e(simulator: str, workdir: Path) -> bool:
    projection_before = len(projection_events)
    sim_log = workdir / "simulator.log"
    sim_proc = subprocess.Popen(
        [simulator], stdout=open(sim_log, "w"), stderr=subprocess.STDOUT, text=True
    )
    try:
        if not wait_for(
            lambda: "running" in sim_log.read_text(errors="ignore"),
            timeout=20,
            interval=1,
        ):
            return record("pairing-e2e", False, "simulator did not start")

        ok1, det1 = run_pin_cycle(workdir, sim_log, "pairing", session_starts=1)
        rec1 = record("pairing-e2e", ok1, det1)
        if not ok1:
            return rec1

        # SESSION_START precedes the MediaProjection consent. Resolve that
        # identified SystemUI window before force-stop; it can outlive the app.
        if not settle_system_dialogs(workdir):
            root = ui_dump()
            texts = [(n.get("text") or n.get("content-desc") or "") for n in root.iter("node")] if root is not None else []
            if root is not None:
                (workdir / "reconnect-blocked-ui.xml").write_text(ET.tostring(root, encoding="unicode"))
            return record("reconnect-e2e", False, f"BLOCKED: projection/permission UI did not settle; focus={current_focus()}; visible={[t for t in texts if t][:25]}")

        projection_ok = projection_verified(workdir, "pairing", projection_before)
        record("projection-consent", projection_ok,
               f"full_screen_confirmed={projection_confirmation_since(projection_before)}; active_projection={projection_ok}")
        if not projection_ok:
            return False
        identities = verified_identities(sim_log)
        if not identities:
            return record("pairing-identity", False, "BLOCKED: simulator did not verify a stable sender identity")
        expected_identity = identities[-1]

        # Reconnect cycle on the SAME simulator process: tear the session down
        # and run a second full connect to prove reconnection works end-to-end.
        shell("am", "force-stop", PKG)
        time.sleep(2)
        shell("wm", "dismiss-keyguard")
        proc = adb("shell", "am", "start", "-W", "-n", ACTIVITY, timeout=40)
        (workdir / "reconnect-start.txt").write_text(
            f"exit={proc.returncode}\n{proc.stdout}\n{proc.stderr}\n")
        start_ok = launch_succeeded(proc)
        deadline = time.time() + 45
        while start_ok and time.time() < deadline:
            focus = current_focus().lower()
            if "permissioncontroller" in focus or "packageinstaller" in focus:
                handle_permission_dialogs()
            elif "systemui" in focus or "mediaprojection" in focus:
                if not handle_projection_consent():
                    handle_projection_selector(workdir)
            elif foreground_verified() and app_pid():
                break
            time.sleep(1)
        if not start_ok or not foreground_verified() or not app_pid():
            # Persist the full logcat for the artifact, then fail fast with
            # the crash-buffer excerpt and the visible UI instead of wandering.
            full = shell("logcat", "-d", "-t", "400") or ""
            (workdir / "reconnect-logcat.txt").write_text(full)
            root = ui_dump()
            texts: list[str] = []
            if root is not None:
                (workdir / "reconnect-focus-ui.xml").write_text(
                    ET.tostring(root, encoding="unicode")
                )
                for n in root.iter("node"):
                    t = (n.get("text") or "").strip() or (
                        n.get("content-desc") or ""
                    ).strip()
                    if t:
                        texts.append(t)
            rec2 = record(
                "reconnect-e2e",
                False,
                f"app did not come back after relaunch (start_ok={start_ok}, exit={proc.returncode}, start={(proc.stdout + proc.stderr).replace(chr(10), ' | ')[:400]}, focus={current_focus()[:140]})"
                + ("" if root is not None else "; uiautomator dump FAILED")
                + f"; visible={texts[:30]}"
                + f"; crash={crash_evidence()[:400]}",
            )
            return rec1 and rec2
        ok2, det2 = run_pin_cycle(workdir, sim_log, "reconnect", session_starts=2)
        if ok2:
            settle_system_dialogs(workdir)
        alive = bool(app_pid())
        if not alive:
            (workdir / "reconnect-logcat.txt").write_text(
                shell("logcat", "-d", "-t", "400") or ""
            )
            det2 += "; CRASH: " + crash_evidence()[:600]
        resumed_streaming = streaming(workdir)
        reconnect_focus = current_focus()
        if not (ok2 and alive and resumed_streaming and foreground_verified()):
            log = adb("shell", "logcat", "-d", "-t", "2000", timeout=40).stdout
            (workdir / "reconnect-logcat-full.txt").write_text(log)
            lines = log.splitlines()
            relevant = [line for line in lines
                        if re.search(r"[EW] DriveLink:\s*\S", line)
                        or " FATAL EXCEPTION" in line]
            if relevant:
                # Keep exception headers, not just trailing Android stack frames.
                headers = [line for line in relevant if not re.search(r"DriveLink:\s*(?:at |\.\.\. )", line)]
                det2 += "; diagnostics=" + " | ".join(headers[:8])[:1500]
            try:
                det2 += f"; simulator_state={sim_status(workdir).get('state', 'unknown')}"
            except Exception:
                det2 += "; simulator_state=unavailable"
        rec2 = record(
            "reconnect-e2e",
            ok2 and alive and resumed_streaming and foreground_verified(),
            det2 + f"; app_alive={alive}; streaming={resumed_streaming}; focus={reconnect_focus[:160]}",
        )
        if not rec2:
            return False
        # Test kill/relaunch while the session is known to be active. The
        # destructive network test runs afterwards, so a failed network
        # recovery cannot invalidate the kill test's precondition.
        relaunch_ok = kill_relaunch_cycles(workdir, sim_log, expected_identity)
        network_ok = connected_network_drop(workdir)
        network_recovered = streaming(workdir)
        if not network_recovered:
            settle_system_dialogs(workdir)
            if foreground_verified() and app_pid():
                target = session_count(sim_log) + 1
                recovered, recovery_detail = run_pin_cycle(workdir, sim_log, "post-network", target)
                network_recovered = recovered and session_count(sim_log) >= target and streaming(workdir)
            else:
                recovery_detail = f"app not verified foreground after network restore; focus={current_focus()}"
            record("network-recovery", network_recovered, recovery_detail)
        return rec1 and rec2 and network_ok and network_recovered and relaunch_ok
    finally:
        sim_proc.terminate()
        try:
            sim_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            sim_proc.kill()



def is_expected_focus(focus: str) -> bool:
    return bool(re.search(r"\bmCurrentFocus=.*?\sapp\.drivelink\.cast/(?:\.|app\.drivelink\.cast\.)MainActivity(?:[}\s]|$)", focus))


def has_resumed_main(activities: str) -> bool:
    return any(("mResumedActivity" in line or "topResumedActivity" in line)
               and re.search(r"app\.drivelink\.cast/(?:\.|app\.drivelink\.cast\.)MainActivity\b", line)
               for line in activities.splitlines())


def foreground_verified() -> bool:
    focus = current_focus()
    if is_expected_focus(focus):
        return True
    # Some immersive emulator windows transiently report a null focused
    # window. Never infer foreground from that alone: require resumed activity
    # AND a UI dump owned by the app, with no competing system/launcher UI.
    if not re.search(r"mCurrentFocus=\s*null\s*$", focus):
        return False
    if not has_resumed_main(shell("dumpsys", "activity", "activities")):
        return False
    root = ui_dump()
    if root is None:
        return False
    packages = {(n.get("package") or "") for n in root.iter("node")}
    forbidden = ("launcher", "settings", "permissioncontroller", "packageinstaller", "systemui")
    return PKG in packages and not any(any(x in pkg.lower() for x in forbidden) for pkg in packages)


def launch_succeeded(proc: subprocess.CompletedProcess) -> bool:
    output = proc.stdout + "\n" + proc.stderr
    return (proc.returncode == 0
            and re.search(r"(?m)^Status:\s*ok\s*$", output) is not None
            and re.search(r"(?m)^Activity:\s*app\.drivelink\.cast/(?:\.|app\.drivelink\.cast\.)MainActivity\s*$", output) is not None
            and not re.search(r"(?im)^(?:Error|Exception):", output))


def session_count(sim_log: Path) -> int:
    return sim_log.read_text(errors="ignore").count("SESSION_START")


def streaming(workdir: Path) -> bool:
    try:
        return sim_status(workdir).get("state") == "streaming"
    except Exception:
        return False



def classify_failure(started: bool, focus: str, logs: dict[str, str], ui_text: str = "") -> list[str]:
    """Report observed evidence, not speculative causes of a missing activity."""
    labels = []
    crash = logs.get("crash", "")
    events = logs.get("events", "")
    if "FATAL EXCEPTION" in crash and PKG in crash:
        labels.append("crash evidence")
    if any("am_anr" in line and PKG in line for line in events.splitlines()):
        labels.append("ANR evidence")
    if not started:
        labels.append("activity launch failure")
    low = focus.lower()
    if "mediaprojection" in low or any(marker in ui_text for marker in CONSENT_TITLE_MARKERS):
        labels.append("MediaProjection selector")
    if "permissioncontroller" in low or "packageinstaller" in low:
        labels.append("system permission dialog")
    if not labels:
        labels.append("no classified failure evidence")
    return labels



def projection_confirmation_since(index: int) -> bool:
    return any(event["event"] == "confirm_full_screen" for event in projection_events[index:])


def projection_verified(workdir: Path, label: str, since: int) -> bool:
    dump = adb("shell", "dumpsys", "media_projection", timeout=30)
    (workdir / f"{label}-media-projection.txt").write_text(
        f"exit={dump.returncode}\nstdout:\n{dump.stdout}\nstderr:\n{dump.stderr}\n")
    # AOSP's current projection entry is '(package, uid=...): TYPE_SCREEN_CAPTURE'.
    return (projection_confirmation_since(since) and dump.returncode == 0
            and re.search(r"\(" + re.escape(PKG) + r",\s*uid=\d+\):", dump.stdout) is not None)


def verified_identities(sim_log: Path) -> list[str]:
    return re.findall(r"DEVICE_IDENTITY verified: fingerprint=([0-9A-Fa-f]{64})\s+trusted=(?:true|false)",
                      sim_log.read_text(errors="ignore"))


def process_snapshot() -> subprocess.CompletedProcess:
    return adb("shell", "pidof", PKG)


def process_absent(proc: subprocess.CompletedProcess) -> bool:
    # adb returns exit 1 for a successful pidof lookup with no matching process.
    return proc.returncode == 1 and not proc.stdout.strip() and not proc.stderr.strip()


def run_start_with_evidence(workdir: Path, attempt: int) -> subprocess.CompletedProcess:
    try:
        proc = adb("shell", "am", "start", "-W", "-n", ACTIVITY, timeout=40)
    except subprocess.TimeoutExpired as exc:
        def text(value):
            return value.decode(errors="replace") if isinstance(value, bytes) else value or ""
        proc = subprocess.CompletedProcess(exc.cmd, 124, text(exc.stdout), text(exc.stderr) + "\nTimed out after 40 seconds")
    evidence = f"exit={proc.returncode}\nstdout:\n{proc.stdout}\nstderr:\n{proc.stderr}\n"
    (workdir / f"kill-relaunch-{attempt}-start.txt").write_text(evidence)
    if not launch_succeeded(proc):
        print(f"=== am start -W full output, attempt {attempt} ===\n{evidence}", flush=True)
    return proc

def connected_network_drop(workdir: Path) -> bool:
    connected = streaming(workdir)
    before = app_pid()
    disabled = adb("shell", "svc", "wifi", "disable")
    off = wait_for(lambda: "wifi is disabled" in shell("cmd", "wifi", "status").lower(), timeout=20)
    during = app_pid()
    enabled = adb("shell", "svc", "wifi", "enable")
    on = wait_for(lambda: "wifi is enabled" in shell("cmd", "wifi", "status").lower(), timeout=30)
    after = app_pid()
    ok = (connected and bool(before) and before == during == after
          and disabled.returncode == 0 and enabled.returncode == 0 and off and on)
    return record("network-drop", ok, f"streaming_before={connected}; wifi_off={off}; wifi_on={on}; "
                  f"commands={disabled.returncode}/{enabled.returncode}; pid={before}->{during}->{after}")


def kill_relaunch_cycles(workdir: Path, sim_log: Path, expected_identity: str) -> bool:
    passes = 0
    for attempt in range(1, 6):
        settle_system_dialogs(workdir)
        was_streaming = streaming(workdir)
        projection_before = len(projection_events)
        before_proc = process_snapshot()
        old_pids = before_proc.stdout.strip().split() if before_proc.returncode == 0 else []
        # Timestamp limits the diagnostics to this attempt without erasing prior logs.
        since = shell("date", "+%m-%d %H:%M:%S.000")
        force = adb("shell", "am", "force-stop", PKG)
        after_stop = process_snapshot()
        stopped = (bool(old_pids) and force.returncode == 0 and process_absent(after_stop))
        status_history = []
        def prior_session_ended() -> bool:
            try:
                state = sim_status(workdir).get("state", "unknown")
            except Exception as exc:
                state = f"status-error:{type(exc).__name__}"
            status_history.append(state)
            return state == "waiting"
        prior_closed = stopped and wait_for(prior_session_ended, timeout=15, interval=1)
        (workdir / f"kill-relaunch-{attempt}-prior-status.json").write_text(json.dumps(status_history))
        # Count only events after the old process and connection are gone.
        before = session_count(sim_log)
        identity_count_before = len(verified_identities(sim_log))
        (workdir / f"kill-relaunch-{attempt}-stop.txt").write_text(
            f"pid_before_exit={before_proc.returncode}\npid_before={before_proc.stdout}\n"
            f"force_exit={force.returncode}\nforce_stdout={force.stdout}\nforce_stderr={force.stderr}\n"
            f"pid_after_exit={after_stop.returncode}\npid_after={after_stop.stdout}\npid_stderr={after_stop.stderr}\n")
        shell("wm", "dismiss-keyguard")
        proc = run_start_with_evidence(workdir, attempt)
        started = launch_succeeded(proc)
        deadline = time.time() + 30
        while started and time.time() < deadline:
            focus = current_focus().lower()
            if "permissioncontroller" in focus or "packageinstaller" in focus:
                handle_permission_dialogs()
            elif "systemui" in focus or "mediaprojection" in focus:
                if not handle_projection_consent():
                    handle_projection_selector(workdir)
            elif foreground_verified() and app_pid():
                break
            time.sleep(1)
        focus = current_focus()
        pid = app_pid()
        activities = shell("dumpsys", "activity", "activities")
        (workdir / f"kill-relaunch-{attempt}-activities.txt").write_text(activities)
        resumed = has_resumed_main(activities)
        new_pids = pid.split()
        visible = started and bool(pid) and not set(old_pids).intersection(new_pids) and foreground_verified() and resumed
        restored = False
        detail = "session not attempted"
        if visible and was_streaming:
            # An automatic reconnect may have completed before the UI inspection.
            if session_count(sim_log) > before and streaming(workdir):
                restored, detail = True, "new SESSION_START and streaming (automatic)"
            else:
                restored, detail = run_pin_cycle(workdir, sim_log, f"kill-{attempt}", before + 1)
                restored = restored and session_count(sim_log) > before and streaming(workdir)
            if restored:
                settle_system_dialogs(workdir)
            restored = restored and bool(app_pid()) and foreground_verified()
        new_identities = verified_identities(sim_log)[identity_count_before:]
        identity_ok = bool(new_identities) and all(identity == expected_identity for identity in new_identities)
        projection_ok = projection_verified(workdir, f"kill-relaunch-{attempt}", projection_before)
        logs = {}
        for buffer in ("main", "system", "events", "crash"):
            args = ["logcat", "-d", "-b", buffer]
            if since:
                args += ["-T", since]
            log = adb("shell", *args, timeout=40)
            logs[buffer] = log.stdout + log.stderr
            (workdir / f"kill-relaunch-{attempt}-{buffer}.log").write_text(logs[buffer])
        root = ui_dump()
        if root is not None:
            (workdir / f"kill-relaunch-{attempt}-ui.xml").write_text(ET.tostring(root, encoding="unicode"))
        ui_text = " ".join((n.get("text") or "") for n in root.iter("node")) if root is not None else ""
        classifications = classify_failure(started, focus, logs, ui_text)
        no_crash_or_anr = not any(x in classifications for x in ("crash evidence", "ANR evidence"))
        ok = stopped and prior_closed and was_streaming and visible and restored and identity_ok and projection_ok and no_crash_or_anr
        passes += int(ok)
        record(f"kill-relaunch-attempt-{attempt}", ok,
               f"old_pid={','.join(old_pids) or '-'}; stopped={stopped}; prior_session_closed={prior_closed}; prior_states={status_history[-5:]}; start_ok={started}; exit={proc.returncode}; start={(proc.stdout + proc.stderr).replace(chr(10), ' | ')[:300]}; pid={pid or '-'}; focus={focus[:160]}; resumed={resumed}; "
               f"previous_streaming={was_streaming}; restored={restored}; same_identity={identity_ok}; full_screen_projection={projection_ok}; "
               f"classification={classifications}; {detail}")
    return record("kill-relaunch", passes == 5, f"{passes}/5 successful; each requires fresh SESSION_START and streaming")


def finish(workdir: Path, success: bool | None = None) -> int:
    recorded_success = all(r["ok"] for r in results)
    success = recorded_success if success is None else bool(success and recorded_success)
    for i, event in enumerate(projection_events, start=1):
        (workdir / f"projection-event-{i:02d}-{event['event']}.xml").write_text(event["ui"])
    report = {
        "success": success,
        "environment": "emulator (CI)",
        "package": PKG,
        "phases": results,
    }
    (workdir / "device-validation-results.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False)
    )
    lines = ["", "### Device validation (emulator)", ""]
    lines.append("| Phase | Result | Detail |")
    lines.append("|---|---|---|")
    for r in results:
        lines.append(
            f"| {r['phase']} | {'PASS' if r['ok'] else 'FAIL'} | {r['detail']} |"
        )
    summary_path = workdir / "device-validation-summary.md"
    summary_path.write_text("\n".join(lines) + "\n")
    gh_summary = Path(__import__("os").environ.get("GITHUB_STEP_SUMMARY", ""))
    if str(gh_summary) not in ("", "."):
        with gh_summary.open("a") as f:
            f.write("\n".join(lines) + "\n")
    print(f"device validation {'PASSED' if success else 'FAILED'}")
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
