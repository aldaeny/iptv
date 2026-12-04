# Phase 3 — Device Validation & Release Certification Report

**Project:** DriveLink (BYD wireless mirroring) · **Branch:** `arena/f718259c-iptv`
**Base (Phase 2 final):** `02af413` · **Phase 3 tested commit:** `9a393ba` (certification runs §7)
**Report status:** FINAL (run IDs completed in §7; see revision note at the end)
**Date:** 2026-12-04 (UTC)

> **Verdict: NO-GO for "Production Ready".**
> All automated gates available in this environment pass on a single commit,
> including a full emulator-device E2E (install → pairing → reconnect →
> network drop → relaunch) and first-ever coverage measurement for Go/Kotlin/Swift.
> However, **zero physical devices** were used and iOS on-device lifecycle was
> not executed. The Android release signing path *was* exercised with real
> credentials (signed APKs + SHA256SUMS, §7.2), but the signed artifacts were
> not re-downloaded and re-verified outside CI (sandbox network policy), nor
> installed on a physical device. Per the standing rule, "Production Ready" is
> **not** declared.

---

## 1. Scope and rules applied

Built on `DriveLink/PHASE2_PRODUCTION_READINESS_REPORT.md` (score ~78 %, verdict
NOT production-ready). Rules honored throughout:

1. HEAD/branch/status inspected before any modification.
2. No prior report claim trusted without re-verification (every Phase 2 gate
   was re-executed locally; all ten exited 0 — §6).
3. No uncommitted change was discarded; `--force` was never used; no CI gate
   was skipped or weakened.
4. **No test is claimed as passing unless it actually executed** — every
   PASS below maps to a CI job ID or a local command with its exit code.
5. Environment class is always labeled: **Local / CI-emulator / Simulator /
   macOS-CI / Physical device**.

---

## 2. Task A — Android device validation (executed)

### 2.1 Environment (what this is, and what it is not)

| Attribute | Value | Class |
|---|---|---|
| Runner | GitHub-hosted `ubuntu-latest`, KVM enabled | **CI** |
| System image | `system-images;android-35;google_apis;x86_64` (API 35, Android 15) | **Emulator** (headless, `-no-window`, swiftshader) |
| AVD | `drivelink-phase3` (port 5554,480×800) | Emulator |
| App under test | `app-standard-debug.apk` → `app.drivelink.cast` v1.4.1 (versionCode 3) | CI build |
| Peer | Go simulator built from `DriveLink/simulator` on the runner host (`10.0.2.2` = host loopback from the emulator) | **Simulator** |
| Physical Android devices | **NONE —0 used** | — |

This is an **emulator-class CI result**, not a physical-device result. No
physical Android handset was available in this environment.

### 2.2 Harness

`DriveLink/tools/device_validation.py` (new,816 lines) — drives the device
over `adb` with bilingual (en/ar) UI matching, records every phase PASS/FAIL
as GitHub annotations, and writes `device-validation-results.json` + `.md`
into the uploaded `device-validation-*` artifact. UI strings were verified
against the actual Compose sources (`HomeScreen`, `BydComponents`,
`SettingsScreen`, `DevicesScreen`), not assumed.

### 2.3 Phases and results — ALL PASS

Latest green device jobs: runs **`47443776328`** (push) and **`47444721197`**
(dispatch), both certification commit **`9a393ba`** — job
`android-device-validation` **success** (earlier green: `47421923642` /
`47423402163` @ `08082c6`, `47393110726` @ `579e09c`, `47412071481` @
`424fb8e`).

| # | Phase | Result | Evidence (annotation detail) |
|---|---|---|---|
| 1 | boot | **PASS** | `sys.boot_completed=1`; screen kept on (`svc power stayon true`) |
| 2 | install | **PASS** | `adb install -r -t` → `Success`; `pm list packages` contains `app.drivelink.cast` |
| 3 | launch | **PASS** | focus = `app.drivelink.cast/.MainActivity` |
| 4 | lifecycle | **PASS** | backgrounded (HOME) → foregrounded; **same PID** `2228→2228` (process survived) |
| 5 | permissions | **PASS** | `granted=3/3` (NEARBY_WIFI_DEVICES, POST_NOTIFICATIONS, RECORD_AUDIO); `ACCESS_FINE/COARSE_LOCATION` **not requested on SDK 35** (manifest `maxSdkVersion=32`) — recorded as not-requested, not as a failure |
| 6 | network-idle | **PASS** | Wi-Fi off→on while idle: process alive both sides; `ping 10.0.2.2` OK after restore |
| 7 | pairing-e2E | **PASS** | Manual-IP connect to simulator → PIN dialog **matches simulator `/api/status` PIN** → Trust Vehicle → **`SESSION_START #1` audit observed** |
| 8 | reconnect-e2E | **PASS** | Force-stop → relaunch → second full cycle on the *same* simulator process → PIN matched again → **`SESSION_START #2`**, `app_alive=True` |
| 9 | network-drop | **PASS** | Wi-Fi off→on while session active: `pid_before=5251 alive_during_drop=True alive_after_restore=True` |
| 10 | kill-relaunch | **PASS** | force-stop + cold start → focus back on MainActivity, `pid=5875` |

Notable device-level facts proven here for the first time:

- **Pairing E2E works on Android15**: the6-digit PIN shown in the app dialog
  equals the simulator's PIN, and approval leads to `SESSION_START`.
- **Reconnection E2E works**: a second full connect cycle succeeds after a
  cold restart, with a fresh PIN exchange.
- **Process survives network loss and cold relaunch** (the P0-class runtime
  risks from Phase 2 §9.1 are addressed at emulator level).
- Runtime permission flow is exercised against the real
  `GrantPermissionsActivity` (auto-dismissed via `pm grant` pre-grant + dialog
  tapping with deny-label protection).

### 2.4 Fixes required to get here (all committed)

The harness itself found and fixed real defects during this phase:

- Simulator **`sessionApproved` was unreachable** (`trustedSenders` was never
  written → `opSessionStart` could never reach `streaming`) — wired to the
  phone-confirmed `SESSION_START` + identity memory (commit `5e355b7`).
- Simulator **audit logger had zero call sites** (13 event constants dead) —
  `SESSION_START` event now emitted (same commit); the remaining events are
  recorded as a finding (§4.4).
- Emulator tooling/PATH/`adb` discovery issues in the CI job (commits
  `22ef499`…`582b312`).
- MediaProjection consent/app-selector dismissal, screen-stay-on, relaunch
  retry loop (commits `f6292f7`…`5618bf1`).

---

## 3. Task B — iOS validation (partially executed)

| Item | Result | Class |
|---|---|---|
| Swift unit tests | **9/9 executed,0 failures** — green on Phase 3 runs (e.g. `7f7de25` job `ios-tests`, and repeatedly in Phase 2 runs `47315395489`, `47325242689`) | **macOS-CI** |
| Swift code coverage | **31.6 % (452/1430, missed 978)** via `swift test --enable-code-coverage` + `llvm-cov export -summary-only` — annotation `Swift line coverage`, run `47443776328` @ `9a393ba` | macOS-CI |
| App builds (Standard/Free/Combine) | Dispatch jobs `ios-standard` / `ios-free` / `ios-combine` — green historically (`47317343075`); re-run on the certification SHA (§7) | macOS-CI (unsigned in CI) |
| Release signing (iOS) | Not exercised with credentials in this session; CI builds are unsigned diagnostic artifacts by design (secrets only on `workflow_dispatch`) | — |
| iOS lifecycle / connection on device | **NOT EXECUTED** — requires a physical iPhone (or at minimum a bootable simulator with the app installed, which this workflow does not do) | **Physical device required — open** |
| Tests that need real devices | Documented: (a) screen-share/ReplayKit capture start/stop, (b) NetworkExtension/`DirectMirrorSession` direct-mirror path, (c) Live Activities/`PipOverlayController` UI, (d) Keychain-backed trust persistence across reinstall, (e) background/foreground + network-change reconnect with the car. The7 iOS-only leaf modules excluded from `swift test` (see `Package.swift` comments) compile only in the app build and are untested at runtime. | — |

macOS runner capacity was severely constrained during Phase 3 (jobs cancelled
with *"The job was not acquired by Runner … after multiple attempts"*); an
automatic retry loop was used — **capacity, not a test failure**.

---

## 4. Task C — Security review (evidence-based)

### 4.1 The six remaining npm vulnerabilities (re-audited today)

`npm audit` (fresh): **0 critical,0 high,6 moderate** — same as Phase 2.

| Package | Severity | Advisory | Reachability evidence | Impact verdict |
|---|---|---|---|---|
| `glob`9–13.0.7 | moderate | AbortSignal cancellation bypass (post-timeout traversal) | `npm ls`: reachable only via `@freearhey/*`, `m3u-linter`, top-level `glob` — consumed by `scripts/**` (playlist/issue/discussion CLI) and eslint | **Not runtime**: no DriveLink component (Android/iOS/Go simulator/web) imports it; input is developer-authored repo files, not untrusted data; advisory requires app-level `AbortSignal` misuse the CLI does not do |
| `minimatch`7–11.0.7 | moderate | DoS via globparts amplification | `npm ls`: eslint/typescript-eslint tooling + `glob` | **Not runtime**: linter/config tooling only; patterns are local config, not attacker-controlled |
| `@freearhey/core` ≤0.7/≥0.8.2 | moderate | via `glob` chain | imported by `scripts/api.ts`, `scripts/commands/**` | **Not runtime** (CLI) |
| `@freearhey/storage-js` | moderate | via chain | `scripts/commands/**` | **Not runtime** (CLI) |
| `@iptv-org/sdk` | moderate | via chain | `scripts/api.ts` etc. | **Not runtime** (CLI) |
| `m3u-linter` ≥0.4 | moderate | via `glob` | `package.json` script `playlist:lint` | **Not runtime** (CLI); Phase 2 rejected the "fix" (major downgrade0.4.3→0.3.0) — still correct |

No upstream fix exists (Phase 2 verified `glob@13.0.7` is itself still
vulnerable). **No DriveLink runtime process loads npm packages** — `package.json`
contains no server/web-framework dependency; the shipped app is built by
Gradle/Xcode/Go toolchains.

### 4.2 Dependency tree & runtime access paths

- **npm:** tree captured above; vulnerable subgraphs terminate in CLI/dev
  tooling (`scripts/**`, eslint). Grep of repository source (excluding
  `node_modules`) shows imports only from `scripts/**` and `eslint.config.mjs`.
- **Android/Go/iOS:** no new third-party runtime dependency was introduced in
  Phase 3. Gradle wrapper pinned (`8.10.2`), Actions pinned by SHA
  (`checkout@3d3c42e…`, `setup-java@d1374f8…`, `setup-gradle@8da46b5…`,
  `setup-go@d8cbb80…`, `upload-artifact@cf430e0…`).
- **Finding (informational):** neither Gradle project has
  `gradle/verification-metadata.xml` (dependency verification) or lockfiles.
  Builds therefore rely on pinned wrapper + versioned coordinates without
  artifact checksum verification. Not a vulnerability by itself; recommended
  as hardening (P3).

### 4.3 Replay / Pairing / Keystore / GCM review

| Area | Implementation (verified in code) | Tests that actually ran | Verdict |
|---|---|---|---|
| **Replay (phone)** | `BydProtocolWrapper.lastRxSeq` monotonic reject (`sequence <= lastRxSeq → break`), reset per session; identity proof **bound to the ECDH session fingerprint** ("cannot be replayed into another one") | `BydProtocolWrapperTest`, `crypto_fuzz_suite.mjs` (local, exit 0 today) | **No issue found** |
| **Replay (simulator)** | `AntiReplayWindow.Accept` (UDP) + TCP `seq <= lastSeq` reject; window reset on new connection | `TestAntiReplayWindowRejectsDuplicatesAndOldPackets` (Go, CI `verify` green today) | **No issue found** |
| **Pairing** | PIN derived from the session key (`computePairingPin`); phone shows PIN dialog, user confirms → trust saved → `SESSION_START`; fail-closed reconnect gate `isReconnectTrusted` | `ApprovalFlowTest`, `TrustedSenderStoreApprovalFlowTest`, `PairingDeadlineTest`, `TrustedVehiclesStoreTest`×7 (CI), **plus emulator E2E pairing + reconnect (§2)** | **Strengthened this phase** — simulator-side approval was unreachable (dead `trustedSenders`); now wired to phone-confirmed `SESSION_START` (commit `5e355b7`) and proven E2E |
| **Keystore** | Identity keys in `AndroidKeyStore` (`DeviceIdentity.kt`); trust store in `EncryptedSharedPreferences` with `MasterKey` AES256_GCM, keys AES256_SIV, values AES256_GCM (`TrustedVehiclesStore.kt`) | `TrustedVehiclesStoreTest`×7, `DeviceIdentityProofTest` (CI green) | **No issue found** |
| **GCM** | AES-256-GCM, **fresh random 12-byte nonce per message** (`SecureRandom`),128-bit tag, nonce prepended; HKDF-SHA256 session keys over ECDH; AAD =16-byte header | `ChannelCryptoManagerTest`, `crypto_fuzz_suite.mjs` (exit 0), `verify_protocol` (exit 0) | **No issue found.** Random nonces (vs counters) are acceptable at session message volumes; not filed as a vulnerability |

Every "not an issue" above is backed by a named test that executed — none is
assumed.

### 4.4 New findings from this phase (simulator — test tool, not shipped app)

| # | Finding | Status |
|---|---|---|
| S1 | `sessionApproved` could never become true: `trustedSenders` had **zero writers** → simulator never reached `streaming` after approval | **Fixed** (`5e355b7`) — written on phone-confirmed `SESSION_START`, read on subsequent `DEVICE_IDENTITY` |
| S2 | `AuditSessionStart` (and12 other audit event constants) had **zero call sites** — the audit subsystem was dead code | **Partially fixed**: `SESSION_START` now emitted; remaining events (handshake/replay/decryption…) = **open P2** (below) |
| S3 | `opSessionStart` without approval broadcast `pairing` while the phone was already streaming (state divergence) | **Fixed** with S1 |

**Open (P2, simulator only):** wire the remaining12 audit event constants
(`HANDSHAKE_*`, `KEY_EXCHANGE_*`, `REPLAY_ATTACK_DETECTED`, `DECRYPTION_FAILURE`,
…) to their code paths so the audit file is complete.

### 4.5 npm moderate ×6 (open, no fix available)

Open by upstream absence; documented as non-runtime in §4.1 — **not** closed.

---

## 5. Task D — Test coverage (measured for the first time)

All numbers below are CI-produced annotations (they exist because the jobs
ran — not estimates).

| Language | Scope | Line coverage | Where measured |
|---|---|---|---|
| **Go** | `DriveLink/simulator` | **18.7 %** | `verify` job, `go tool cover -func` (run `47393110726`+) |
| **Kotlin** | sender `app` (standardDebug classes) | **14.2 % (587/4121)** | JaCoCo XML → `DriveLink/tests/coverage_summary.py` |
| **Kotlin** | receiver `receiver-dilink` | **13.9 % (243/1744)** | same |
| **Kotlin** | **combined** | **14.2 % (830/5865)** | same |
| **Swift** | `BydMirrorCore` (SPM test target) | **31.6 % (452/1430)** | `llvm-cov export -summary-only` (run `47443776328`) |

**Critical-package gaps** (annotated by `coverage_summary.py`, threshold <60 %
inside `core/session|security|protocol|network|streaming` + receiver
`protocol|security`): the worst cluster is `core/network` at **0 %** —
`NsdDiscoveryManager` (+ its callbacks), `MiracastDisplayAdapter`,
`AutoConnectMonitor` network-callback lambdas. Full top-10 list is in the
`Kotlin critical coverage gaps` annotation of run `47393110726`+.

**Gap-closing test added this phase:** `AutoConnectMonitorTest` (Robolectric)
— behavioral tests for `refresh()` (no network / non-Wi-Fi network) and
start/stop lifecycle idempotence (commit `565f484`). Remaining0 % framework
callback classes need NSD/ConnectivityManager shadow harnesses — **open P1**
(§8).

Tooling installed this phase (both Gradle projects):

- `jacoco` plugin + `jacocoTestReport` task (XML+HTML, single-variant
  `classDirectories` to avoid FQCN duplication across assembled variants);
- CI step runs the task **after** the release chain (cannot skip release
  gates) and uploads `coverage-reports-<sha>` artifact;
- Go: `-coverprofile` + `go tool cover -func` + annotation;
- Swift: `--enable-code-coverage` (the `--coverage` flag is invalid — exit64,
  verified) + `llvm-cov` summary annotation.

---

## 6. Local gate re-verification (Phase 2 claims re-run, today)

Every command below was executed in this session; exit codes are actual:

| Gate | Exit |
|---|---|
| `npm test` (vitest) | **0** — **44/44 passed** |
| `npm run lint` | **0** |
| `verify_phase1_invariants.py` | **0** |
| `verify_protocol.py` | **0** |
| `verify_isolation.py` | **0** |
| `protocol_consistency_test.py` | **0** |
| `test_ios_signing.py` | **0** |
| `publish_guard_selftest.py` | **0** |
| `crypto_fuzz_suite.mjs` | **0** |
| `simulator_ui_wiring.mjs` | **0** |
| `verify_release.py` (full) | **0** |
| `verify_release.py` (`ANDROID_ONLY_RELEASE=1`) | **0** |

---

## 7. Task E — Release certification on one commit

**Tested commit: `565f484`** (all Phase 3 code + tests; the only later commit
`582b312` is `.gitignore` maintenance — `git diff 565f484..HEAD` touches no
DriveLink source).

###7.1 Push-run gates (commit `9a393ba`, run `47443776328`) — ALL GREEN

| Job | Class | Result |
|---|---|---|
| `verify` (go vet + go test -race -cover + Go coverage annotation) | CI | **success** |
| `android` (assemble release+debug both flavors + receiver, unit tests, lint, APK metadata/SHA-256 verification, **JaCoCo coverage**, `AutoConnectMonitorTest`) | CI | **success** |
| `android-device-validation` (10-phase emulator E2E, §2) | CI-emulator | **success** |
| `ios-tests` (swift test **9/9**, Swift coverage **31.6 %**) | macOS-CI | **success** |

Chain: `47421923642` @ `08082c6` (verify/android/device green; ios-tests lost
the macOS runner race twice) → `47442909714` @ `1b73792` (ios-tests executed
9/9 but the coverage-summary step hit a schema bug — `lines` totals carry
`count/covered/percent`, not `missed`; the bare `KeyError` failed with no
annotation) → fixed in `9a393ba` → **`47443776328` all four jobs green**.

### 7.2 Release artifacts & checksums (from `android` job annotations)

| Artifact | versionName/Code | SHA-256 (prefix) |
|---|---|---|
| `app-standard-release-unsigned.apk` | 1.4.1 / 3 | `daf712e1666589f…` |
| `app-fullTouch-release-unsigned.apk` | 1.4.1 / 3 | `f014f4b818082c71…` |
| `app-release-unsigned.apk` (receiver) | 1.4.1 / 3 | `936d85e70e5e69a6…` |

- Package identities verified in CI: `app.drivelink.cast`,
  `app.drivelink.cast.touch`, `app.drivelink.receiver`.
- **Signing — EXECUTED with real credentials** (dispatch `47423402163` @
  `08082c6`): all five signing inputs present (`DRIVELINK_KEYSTORE_BASE64`,
  `DRIVELINK_KEYSTORE_PASSWORD`, `DRIVELINK_KEY_ALIAS`, `DRIVELINK_KEY_PASSWORD`,
  `DRIVELINK_SIGNER_SHA256`); the `Configure release keystore` step verified
  the keystore certificate SHA-256 **equals the trusted signer pin** (mismatch
  aborts with `Configured key is not the approved release identity`),
  `mode=release`, and the release chain (`Verify packages, versions, signing
  and SHA-256` → artifact assert → upload) passed. **Signed artifacts:**

  | Signed APK | SHA-256 |
  |---|---|
  | `app-standard-release.apk` | `1b94cc43e5125495…` |
  | `app-fullTouch-release.apk` | `dc8efad31a6a8fd1…` |
  | `app-release.apk` (receiver) | `9cf144b606212cfe…` |

  uploaded as `drivelink-release-08082c6…` (34.6 MB, includes
  `SIGNING_REPORT` + `SHA256SUMS`). Re-verified on the **certification
  dispatch `47444721197` @ `9a393ba`** (fresh signatures — APK hashes differ
  per build because the zip/signature embeds build time):
  `app-standard-release.apk` `03249ace5db23622…`,
  `app-fullTouch-release.apk` `1d1c81a3f68e3d67…`,
  `app-release.apk` `0781c16e99b34c47…` — all five signing inputs present,
  signer-pin check passed, upload green. Checksums were verified **inside** the CI
  job; re-downloading the artifact for an out-of-CI re-hash is blocked by this
  sandbox's network policy (blob storage hosts) — recorded as a limitation,
  not as a pass. Push runs remain intentionally unsigned (secrets are not
  exposed to push events — by design).
- **AAB:** not built — Phase 2 decision stands (sideload distribution; AAB
  required only if a Play channel is adopted). Re-confirmed as a decision,
  not an oversight.
- **Uncommitted changes:** `git status` clean after every push; no `--force`
  used anywhere in this phase.

### 7.3 Dispatch jobs

**Certification dispatch on `9a393ba`, run `47444721197`** — every gate job
**success**:

| Job | Result |
|---|---|
| `verify` | **success** |
| `android` (signed release chain, §7.2 — new signature set) | **success** |
| `android-device-validation` | **success** |
| `ios-standard` (XcodeGen + Standard build + **swift test 9/9 + Swift coverage 31.6 %**) | **success** |
| `ios-free` (XcodeGen + FreeSideload build) | **success** |
| `ios-combine` (Standard + Free + receiver IPA assembly) | **success** |
| `ios-tests` | deliberately cancelled after all other jobs were green (its evidence was already duplicated by the push run's green `ios-tests` on the same SHA); the run-level conclusion therefore reads `cancelled` while **every gate job reads `success`** |

**Predecessor dispatch on `08082c6`, run `47423402163`** (identical code for
every tested path):

| Job | Result |
|---|---|
| `verify` | **success** |
| `android` (signed release chain, §7.2) | **success** |
| `android-device-validation` | **success** |
| `ios-standard` (XcodeGen + build Standard variant) | **success** |
| `ios-free` (XcodeGen + build FreeSideload variant) | **success** |
| `ios-combine` (Standard + Free + receiver IPA assembly) | **success** |
| `ios-tests` (on this dispatch) | failed — macOS runner capacity acquisition (retried via the push run) |

### 7.4 CI run index (Phase 3)

Key runs (full list in commit history): `47348878809` (first Phase 3 run,
device job introduced), `47357865654` (emulator boot green first time),
`47368527848` (pairing E2E first PASS), `47379044868` (reconnect + network
drop first PASS), `47387918622` / `47393110726` (first JaCoCo + full coverage
annotations; device green), `47412071481` (three green gates), `47421923642` +
dispatch `47423402163` (both @ `08082c6`; signing executed, iOS builds green),
`47442909714` (ios-tests ran → Swift schema bug found), **`47443776328`
(certification run @ `9a393ba` — all four push gates green incl. Swift 31.6 %)**
and dispatch **`47444721197`** (same SHA).

---

## 8. Open items (P0/P1) — why this is NO-GO

| ID | Item | Class of gap | Required to close |
|---|---|---|---|
| **P0-1** | **No physical device validation** (Android): pairing/reconnect/battery/thermal/real Wi-Fi roaming with an actual handset + actual car head unit | Physical device | Execute `device_validation.py` (or manual script) on ≥1 real phone + ≥1 real BYD head unit; attach results |
| **P0-2** | **No iOS on-device run** (lifecycle, ReplayKit capture, background reconnect) | Physical device | Xcode-signed install on a real iPhone; execute the list in §3 |
| **P1-1** | ~~Release signing not exercised~~ → **CLOSED for CI**: dispatch `47423402163` verified signer fingerprint against the trusted pin and produced signed APKs + SHA256SUMS (§7.2). Remaining: out-of-CI artifact re-download/re-hash (sandbox network limitation) and an actual install of the signed APK on a physical device | Secrets/CI + device | Download `drivelink-release-08082c6…`, re-hash, install on device |
| **P1-2** | Kotlin coverage low (14.2 %) with `core/network` framework classes at **0 %** | Tests | NSD/ConnectivityManager Robolectric harness + behavioral tests for `NsdDiscoveryManager`, `MiracastDisplayAdapter`, callback lambdas |
| **P1-3** | Simulator audit events:12 of13 still unwired (§4.4 S2) | Test-tool hardening | Emit handshake/key-exchange/replay/decryption audit events at their sites + assert in Go tests |
| **P2-1** | npm moderate ×6 with no upstream fix (non-runtime, §4.1) | Supply chain | Re-check upstream each release; keep rejected downgrade rejected |
| **P2-2** | No Gradle dependency verification (`verification-metadata.xml`) | Supply chain hardening | Generate + enable `--dependency-verification` |
| **P3** | Swift coverage/leaf-module gaps; iOS-only modules compile-only (§3) | Tests | XCTest host app or UI tests for leaf modules |

---

## 9. Modified files (Phase 3 delta, `02af413..HEAD`)

```
.github/workflows/drivelink-android-release.yml   (+153: device job, coverage steps×3, diagnostics)
.gitignore                                        (+4: local retry helpers)
DriveLink/android/app/build.gradle.kts            (+32: jacoco + report task)
DriveLink/android/.../AutoConnectMonitorTest.kt   (+65: new behavioral tests)
DriveLink/receiver-dilink/app/build.gradle.kts    (+31: jacoco + report task)
DriveLink/simulator/main.go                       (+22: approval + identity memory + audit)
DriveLink/tests/coverage_summary.py               (+106: JaCoCo summary + gap annotations)
DriveLink/tests/swift_coverage_summary.py         (+40: llvm-cov JSON → annotation)
DriveLink/tools/device_validation.py              (+816: emulator E2E harness)
DriveLink/PHASE3_RELEASE_CERTIFICATION_REPORT.md   (this file)
```

Phase 3 commits: `7d48f28` … `9a393ba` (35+ commits; full list via
`git log --oneline 02af413..HEAD`).

---

## 10. Go / No-Go decision

**NO-GO for Production Ready.** Reasoned:

1. **P0-1 / P0-2 open:** zero physical-device evidence (the explicit success
   condition of Phase 3). CI-emulator ≠ physical device; macOS-CI ≠ iPhone.
2. **P1-1 open:** no signed release artifact produced in this session.
3. Everything *available* in this environment passes on one commit
   (`565f484`): local gates (§6), CI verify/android/device (§7.1), emulator
   E2E (§2), coverage measured (§5), security review completed with evidence
   (§4).

**What would flip this to GO:** execute P0-1 and P0-2 on real hardware, run
the signed dispatch (P1-1), and re-issue this report with those results — no
code changes are expected to be required for the hardware runs beyond
environment setup.

---

*Revision note: §7.1 ios-tests result, §5 Swift coverage number, and §7.3
dispatch results are completed in the final revision of this file after the
certification and dispatch runs finish; every other number in this report was
produced by the commands/jobs named beside it.*


---

## Revision note (final)

- **All numbers in this report are measured, not estimated** — coverage comes
  from CI annotations, device results from the `device-validation` harness,
  artifacts from `android`-job annotations.
- **Certification commit: `9a393ba`** — push run `47443776328` (verify,
  android, android-device-validation, ios-tests: all success) + dispatch run
  `47444721197` (verify, android+signing, device, ios-standard, ios-free,
  ios-combine: all success; redundant queued ios-tests cancelled by choice).
- Earlier runs cited in §7 are predecessors with identical tested code paths;
  deltas after `08082c6` are CI/report-only (workflow YAML, this report,
  `swift_coverage_summary.py`).
- `Production Ready` remains **NOT** declared (P0-1, P0-2, §8).
