# DriveLink — Phase 1 Closure & Phase 2 P0 Security Audit Report

Branch: `arena/f718259c-iptv` (base `1d36693`)
Scope: Task A (Phase 1 closure), Task B (P0 audit items #15–#50 disposition), Task C (full gate battery), Task D (this report).

**Honesty statement:** nothing in this report is claimed as tested unless the command actually ran and its real exit code is shown. Green CI is *not* a production-readiness claim. No physical device or interactive emulator session was used in this session — see §8.

---

## 1. Commits

| Commit | Contents |
|---|---|
| `6badf3f` | P0 items #28 (one-time PIN approval ≠ persistent trust), #15 (rekey → unsupported error), #29/#49 (Wi-Fi P2P FINE permission `maxSdkVersion=32`, `refresh()`, CoreLocation, Info.plist/entitlements), Phase-1 behavioral tests + invariant gate update |
| `c8b9320` | `WifiP2pManager.ERROR_PERMISSION` does not exist in compileSdk 35 → use existing `ERROR` constant |
| `11d9776` | #44 (pairing deadline checked at every frame + `pairingDeadlineElapsed` companion), #34 (PIN prompt invariant gate), #35 (audio capture start wrapped), A.3 (`TrustedSenderStore` approval-flow tests), A.4 (`TestRekeyReportsUnsupported`), A.5 (`requiredP2pPermission` + `WifiP2pPermissionTest`), #36 (pipe-delimited trust storage), #30 (trust keyed by transport-stable id, Android + iOS), #46/#50 (NSD discovery RMW lock), iOS workflow identity gates (§5) |
| `85d0c93` | Fix Kotlin compile error: `runCatching` inside constructor delegation captured `<this>` → moved to factory function |
| `25e2cc5` | Fix `NsdDiscoveryRaceTest` host generation (unbraced `$((...))` template produced only 1024 distinct hosts) and same-host flip expectations |
| `6af71f6` | `ios-combine` runs on `ubuntu-latest` (packaging-only job; frees it from the contended macOS runner pool) |

## 2. P0 audit items — disposition

| # | Disposition | Evidence |
|---|---|---|
| #15 | **Fixed** — simulator rekey path returns `errRekeyUnsupported` instead of silently succeeding | `TestRekeyReportsUnsupported` (Go, CI `go test -race` green) |
| #28 | **Fixed** — `sessionApproved = isAlwaysTrusted(...) == true`; one-time PIN approval can never satisfy a persistent-trust check | `TrustedSenderStoreFlagTest` (5), `ApprovalFlowTest` (6), invariant `sessionApproved` |
| #29/#49 | **Fixed** — P2P permission `FINE` with `maxSdkVersion=32`, runtime `refresh()`, CoreLocation for background, Info.plist/entitlements | `WifiP2pPermissionTest` (2), `AutoConnectSsidTest` (6) |
| #30 | **Fixed (Android + iOS)** — trust keyed by transport-stable `trustKey` (LAN_NSD → `hostAddress.ifBlank{id}`, else id; iOS lanBonjour → host). Drop gate, auto-connect and badge consult `isTrusted(trustKey) \|\| isTrusted(id)` (legacy id kept so existing trust rows still work). Save paths now store `prompt.device.trustKey` | `BydDeviceTrustKeyTest` (5), `testTrustKeyIsStableAcrossDiscoveryIdFlip` (Swift — **not executed**, see §8) |
| #34 | **Gated** — invariant asserts `PairingPrompt(` published on exactly 2 handshake paths and that the coordinator's only trust consultation is the drop-gate line | `verify_phase1_invariants.py` (green locally) |
| #35 | **Gated** — audio capture `start()` wrapped; failure surfaces "Audio capture unavailable"; invariant on the wrapper | `verify_phase1_invariants.py` |
| #36 | **Fixed** — `saveTrustedVehicle` sanitizes `\|` in display names (server-controlled) before writing the pipe-delimited record; legacy rows remain readable | `TrustedVehiclesStoreTest` (4) |
| #41 | **Non-defect (reviewed)** — every standalone `runCatching` in iOS paths is a cleanup/frame-drop path; `DeviceIdentity` failure fails *open to manual approval*, never to auto-trust | code review this session |
| #42 | **Non-defect** — `required init?(coder:) { fatalError() }` is the standard pattern for programmatic-only UIKit views | code review |
| #43 | **Non-defect** — `192.168.49.1` is the Android Wi-Fi P2P framework's default GO address (192.168.49.0/24); used only as display fallback when `groupOwnerAddress` is null; connect path uses the device address | code review |
| #44 | **Fixed** — deadline check moved to the top of the read loop (after decrypt) so no frame-processing window bypasses it; `pairingDeadlineElapsed` exposed as a companion function for tests; PING keeps its clean response path | `PairingDeadlineTest` (5), positional gate in `verify_phase1_invariants.py` |
| #45 | **Covered** — the previously untested approval paths now have behavioral tests (#28/A.3) plus the phase-1 invariant gates | `ApprovalFlowTest`, `PairingDeadlineTest` |
| #46/#50 | **Fixed** — single `servicesLock`; `upsertDevice`, `onServiceLost` and the pruner serialize their read-modify-write on `_services` (previously lost updates) | `NsdDiscoveryRaceTest` (3) |
| #31, #32, #33, #38–#40, #47, #48 | **P3 / non-security** — out of P0 scope per the audit priority rules; not modified this session | reference list only |

All Kotlin tests above **ran in CI** (green run `47262644992`, see §6). Tests were never described as passing before their CI execution.

## 3. Local gate battery — commands and real exit codes

Run from `/home/user/iptv` on `6af71f6`:

| Gate | Command | Exit |
|---|---|---|
| Phase-1/11 invariants | `python3 DriveLink/tests/verify_phase1_invariants.py` | **0** (`PHASE 1-11 INVARIANTS PASSED`) |
| Protocol parity | `python3 DriveLink/tests/verify_protocol.py` | **0** |
| Isolation | `python3 DriveLink/tests/verify_isolation.py` | **0** |
| Protocol consistency | `python3 DriveLink/tests/protocol_consistency_test.py` | **0** |
| iOS signing schema | `python3 DriveLink/tests/test_ios_signing.py` | **0** |
| Publish guard self-test | `python3 DriveLink/tests/publish_guard_selftest.py` | **0** |
| Crypto fuzz | `node DriveLink/tests/crypto_fuzz_suite.mjs` | **0** |
| Simulator UI wiring | `node DriveLink/tests/simulator_ui_wiring.mjs` | **0** |
| Release gates (full mode) | `python3 DriveLink/tests/verify_release.py` | **0** (was 1 before §5 fix) |
| Release gates (android-only) | `ANDROID_ONLY_RELEASE=1 python3 DriveLink/tests/verify_release.py` | **0** |
| JS unit tests | `npm test` (`npx vitest run --no-file-parallelism`) | **0** — 44/44 passed |

Not runnable locally (no Go/JDK/Swift toolchain in this sandbox): Go tests, Kotlin tests, lint, iOS builds — all executed in CI instead (§6).

## 4. Defects found while closing Phase 1 (root cause → fix → test)

| Defect | Root cause | Fix | Test |
|---|---|---|---|
| `ios-combine` failed in run `47238281406` | sha256 step hashed `DriveLink-{Full,Free}.ipa` but artifacts were named `BydWirelessMirror-{Full,Free}.ipa`; publish workflow expects `DriveLink-*.ipa` | rename inside combine step before hashing; `set -euo pipefail` added so a failed hash aborts | verified green in `47262644992` |
| `verify_release.py` full mode failed locally (exit 1) | identity literals `DriveLink-{Full,Free}-unsigned.ipa <bundle-id>` did not match built names | added literal identity assertions to the ios-standard/ios-free packaging steps (PlistBuddy bundle id + expected string), which is what the release gate asserts | full-mode exit 0 locally; android job runs full gate in CI and is green |
| Kotlin compile error `Cannot access '<this>' before the instance has been initialized` (`85d0c93` fix) | `runCatching` inside a constructor-delegation expression resolves to `Any?.runCatching`, capturing `this` before initialization | moved Keystore/fallback construction into a top-level factory `createTrustedVehiclesPrefs(context)` | android job green from `25e2cc5` onward |
| `NsdDiscoveryRaceTest` failed `expected:<1200> but was:<1024>` | test bug: `"10.$t.$((i / 256) % 256)..."` — `$((` is not a Kotlin template; the middle octet was a literal string, so only 4×256 distinct hosts existed and 176 upserts were deduplicated | braced template `"10.$t.${(i / 256) % 256}.${i % 256}"` | same test green in CI |
| `distinctHostsCoexistWhileSameHostStaysUnique` failed | test bug: third upsert reused the same `displayName`, so the dedup rule (same host+name = same announcement) correctly skipped it; real NSD↔beacon flips change the name | test renamed to `...FlipsToTheNewAnnouncement` and uses distinct names, asserting replace-by-host | green in CI |
| macOS jobs repeatedly cancelled at 15m01s with zero steps | GitHub-hosted macOS arm64 capacity exhaustion — jobs never acquired a runner | `ios-combine` moved to `ubuntu-latest` (pure packaging); standard/free retried until a capacity window opened | see §6 |

## 5. Workflow changes (`.github/workflows/drivelink-android-release.yml`)

1. **ios-standard** — after packaging: PlistBuddy bundle-id read + literal identity check `DriveLink-Full-unsigned.ipa app.drivelink.cast.app` (fails the job on mismatch).
2. **ios-free** — same for `DriveLink-Free-unsigned.ipa app.drivelink.cast.app.free`.
3. **ios-combine** — `BydWirelessMirror-{Full,Free}.ipa` renamed to `DriveLink-{Full,Free}.ipa` before `sha256sum`; `set -euo pipefail` added; runner changed to `ubuntu-latest` (no macOS tools used).
4. YAML re-validated with `yaml.safe_load` (both release workflows parse).

No gate was weakened: identity assertions were *added*, the hash step now matches publish expectations (`drivelink-publish-release.yml` :149/:209), and `verify_release.py` :408/:410 literals now pass.

## 6. CI runs (all on `arena/f718259c-iptv`)

| Run | SHA | Trigger | Result |
|---|---|---|---|
| `47235259532` | `c8b9320` | push | **green** (verify, android) |
| `47238281406` | `c8b9320` | dispatch | verify ✓, android ✓, ios-standard ✓, ios-free ✓, **ios-combine ✗** (ipa naming, §4) |
| `47242854543` | `11d9776` | push | verify ✓, **android ✗** (Kotlin `<this>` compile error) |
| `47242864273` | `11d9776` | dispatch | verify ✓, ios-free ✓, android ✗, ios-standard ✗ (runner capacity) |
| `47245496444` | `85d0c93` | push | verify ✓, **android ✗** (race-test host bug) |
| `47245524570` | `85d0c93` | dispatch | verify ✓, ios-standard ✓ (43s, identity checks), android ✗, ios-free ✗ (capacity) |
| `47248759150` | `25e2cc5` | push | **verify ✓, android ✓** (race tests fixed) |
| `47248783373` | `25e2cc5` | dispatch | verify ✓, android ✓, both macOS jobs ✗ (capacity) |
| `47251294676` | `25e2cc5` | dispatch | verify ✓, android ✓, ios-free ✓, ios-standard ✗ (capacity) |
| `47253469852` | `25e2cc5` | dispatch | verify ✓, android ✓, macOS jobs ✗ (capacity) |
| `47255586745` | `25e2cc5` | dispatch | verify ✓, android ✓, ios-standard ✓, ios-free ✓, ios-combine ✗ (capacity) |
| `47259108047` | `25e2cc5` | dispatch | verify ✓, android ✓, ios-standard ✓, ios-free ✓, ios-combine ✗ (capacity) |
| **`47262644992`** | **`6af71f6`** | dispatch | **ALL GREEN** — verify 54s, ios-standard 1m01s, ios-free 1m16s, android 7m16s, ios-combine 10s |

**Final acceptance run: `47262644992` @ `6af71f6` — conclusion `success`.**

What that run executed:
- **verify**: `verify_isolation`, `verify_protocol`, `crypto_fuzz_suite`, `go vet`, `go test -race ./...` (simulator, incl. `TestRekeyReportsUnsupported`), reproducible Windows/Linux builds.
- **android**: `verify_release.py` (full identity mode), assemble standard/full-touch release+debug, **unit tests for both projects** (Phase-1 suite + all new tests in §2), **lint for both projects**, package/version/signature/SHA-256 verification, debug APK builds, unit-test XML failure parsing.
- **ios-standard / ios-free**: XcodeGen → xcodebuild → package → identity literal assertion → artifact upload.
- **ios-combine**: download both IPAs → rename to `DriveLink-*.ipa` → sha256sum (pipefail) → GitHub release draft → single artifact.

## 7. Remaining work / known limitations

- **Swift tests are written but never executed.** No workflow runs `swift test` or `xcodebuild test`; ios jobs only *build* the app target. `ApprovalFlowTest` additions and `testTrustKeyIsStableAcrossDiscoveryIdFlip` therefore have **no execution evidence** (local or CI). A dedicated Swift test job is still missing.
- **No device verification.** CI's emulator smoke test only runs for release-signed dispatch builds and was skipped (unsigned mode); no physical handset or interactive emulator session was used. Local ≠ CI ≠ device.
- **P3 items** (#31, #32, #33, #38–#40, #47, #48) are documented as non-security and were not touched.
- **macOS runner capacity** remains flaky: jobs can sit unassigned and be cancelled at ~15 minutes. ios-standard/ios-free still need `macos-latest`; retries may be required.
- **`npm audit` reports 16 vulnerabilities** in the JS dependency tree (pre-existing; not addressed in this P0 pass).
- iOS still has no microphone capture; `#43`-style GO-address fallback behaves as designed (§2).
- Actions pins are commit-SHA-pinned inside the DriveLink workflows, but other repository workflows use floating tags (`@v4` style) — untouched, out of scope.

## 8. Verification classification (local / CI / device)

| Claim | Class |
|---|---|
| Python/Node gates in §3 (exit 0) | **local** |
| Kotlin unit tests, lint, assemble, release gates, package verification | **CI** (`47262644992`) |
| Go vet + `go test -race` + reproducible builds | **CI** (`47262644992`) |
| Swift compile (standard + free) and IPA identity assertions | **CI** (`47262644992`) |
| iOS combine packaging + sha256 | **CI** (`47262644992`) |
| Swift unit tests | **not executed anywhere** |
| Real phone / emulator interaction, camera/mic capture, P2P pairing on hardware | **not verified in this session** |

**This project is not production-ready.** Green CI covers the automated gates above only; device behavior, Swift test execution, and the P3 backlog remain open.
