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


def adb(*args: str, timeout: int = 30, check: bool = False) -> subprocess.CompletedProcess:
    cmd = ["adb", *args]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=check)


def shell(*args: str, timeout: int = 30) -> str:
    return adb("shell", *args, timeout=timeout).stdout.strip()


def record(phase: str, ok: bool, detail: str) -> bool:
    results.append({"phase": phase, "ok": ok, "detail": detail})
    status = "PASS" if ok else "FAIL"
    print(f"[{status}] {phase}: {detail}")
    if ok:
        print(f"::notice title=device-validation {phase}::PASS — {detail}")
    else:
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
        if "mCurrentFocus" in line or "mFocusedApp" in line:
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


def handle_projection_consent() -> bool:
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
    if not any(m in blob for m in CONSENT_TITLE_MARKERS):
        return False
    for n in root.iter("node"):
        t = (n.get("text") or "").strip()
        if t in CONSENT_START_LABELS:
            b = node_bounds(n)
            if b:
                tap_bounds(b)
                time.sleep(1)
                return True
    return False


PROJECTION_AFFIRMATIVE_LABELS = (
    "Start",
    "Start recording",
    "Share",
    "Share now",
    "Entire screen",
    "Your entire screen",
    "بدء",
    "مشاركة",
    "ابدأ",
    "بدء المشاركة",
    "كل الشاشة",
    "شاشتك كاملة",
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
    # No known control: back out of the selector (cancels the capture request)
    # so the app can continue; a later Trust tap re-requests projection and
    # the standard consent handler takes it from there.
    print("projection selector: no known control, sending BACK", flush=True)
    shell("input", "keyevent", "4")
    time.sleep(1)
    return True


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

    # ---- phase 7: network drop while connected ---------------------------
    # After pairing the TCP session may already be closed; a wifi toggle must
    # never crash the app either way.
    pid_conn = app_pid()
    shell("svc", "wifi", "disable")
    time.sleep(4)
    alive_drop = bool(app_pid())
    shell("svc", "wifi", "enable")
    time.sleep(6)
    alive_restore = bool(app_pid())
    ok = bool(pid_conn) and alive_drop and alive_restore
    all_ok &= record(
        "network-drop",
        ok,
        f"pid_before={pid_conn} alive_during_drop={alive_drop} alive_after_restore={alive_restore}",
    )

    # ---- phase 8: kill + cold relaunch -----------------------------------
    # force-stop clears OUR app but a systemui MediaProjection selector from
    # the previous session survives it — dismiss system UI before asserting.
    shell("am", "force-stop", PKG)
    time.sleep(1)
    adb("shell", "am", "start", "-S", "-W", "-n", ACTIVITY, timeout=40)
    time.sleep(3)
    deadline = time.time() + 45
    last_start = time.time()
    while time.time() < deadline:
        handle_app_error_dialog()
        handle_permission_dialogs()
        handle_projection_selector(workdir)
        if app_in_foreground() and app_pid():
            break
        if not app_pid() and time.time() - last_start > 10:
            adb("shell", "am", "start", "-S", "-W", "-n", ACTIVITY, timeout=40)
            last_start = time.time()
        time.sleep(2)
    ok = app_in_foreground() and bool(app_pid())
    detail = f"focus={current_focus()[:160]} pid={app_pid() or '-'}"
    if not ok:
        detail += f"; death={process_death_evidence()[:500]}"
        detail += f"; crash={crash_evidence()[:300]}"
    all_ok &= record("kill-relaunch", ok, detail)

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
        sim_pin = sim_status(workdir).get("pin")
    except Exception as exc:  # noqa: BLE001 — surfaced as failure detail
        return False, f"simulator status unavailable: {exc}"

    if not sim_pin or sim_pin != pin_dialog["pin"]:
        return False, f"PIN mismatch: dialog={pin_dialog['pin']} simulator={sim_pin}"
    print(f"[{label}] PIN verified on both sides: {sim_pin}", flush=True)

    if not tap_text(T_TRUST, timeout=8):
        return False, "Trust Vehicle button not found"

    # Simulator must record SESSION_START (audit) — and, for the first cycle,
    # reach the streaming state — after the phone's approval.
    def session_start_seen() -> bool:
        try:
            if sim_log.read_text(errors="ignore").count("SESSION_START") >= session_starts:
                return True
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
        f"PIN matched ({'auto' if auto_connected else 'manual'} entry), "
        f"SESSION_START #{session_starts} observed"
    )


def pairing_e2e(simulator: str, workdir: Path) -> bool:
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

        # Reconnect cycle on the SAME simulator process: tear the session down
        # and run a second full connect to prove reconnection works end-to-end.
        shell("am", "force-stop", PKG)
        time.sleep(2)
        shell("wm", "dismiss-keyguard")
        started = adb("shell", "am", "start", "-W", "-n", ACTIVITY, timeout=40)
        time.sleep(3)
        if not app_pid():
            print(
                f"::error title=reconnect am start::rc={started.returncode} "
                f"out={started.stdout.strip()[:300]} err={started.stderr.strip()[:200]}",
                flush=True,
            )
            # Fallback: launcher-intent start (same route a user tap takes).
            monkey_out = shell(
                "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1"
            )
            print(f"::error title=reconnect monkey::out={monkey_out[:200]}", flush=True)
            time.sleep(3)
        deadline = time.time() + 35
        while time.time() < deadline:
            handle_permission_dialogs()
            handle_projection_selector(workdir)
            if app_in_foreground() and app_pid():
                break
            time.sleep(1)
        if not app_in_foreground() or not app_pid():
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
                f"app did not come back after relaunch (focus={current_focus()[:140]})"
                + ("" if root is not None else "; uiautomator dump FAILED")
                + f"; visible={texts[:30]}"
                + f"; crash={crash_evidence()[:400]}",
            )
            return rec1 and rec2
        ok2, det2 = run_pin_cycle(workdir, sim_log, "reconnect", session_starts=2)
        alive = bool(app_pid())
        if not alive:
            (workdir / "reconnect-logcat.txt").write_text(
                shell("logcat", "-d", "-t", "400") or ""
            )
            det2 += "; CRASH: " + crash_evidence()[:600]
        rec2 = record(
            "reconnect-e2e",
            ok2 and alive,
            det2 + f"; app_alive={alive}",
        )
        return rec1 and rec2
    finally:
        sim_proc.terminate()
        try:
            sim_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            sim_proc.kill()


def finish(workdir: Path, success: bool | None = None) -> int:
    if success is None:
        success = all(r["ok"] for r in results)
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
