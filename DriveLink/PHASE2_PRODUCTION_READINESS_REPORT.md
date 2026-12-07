# DriveLink — Phase 2 Production Readiness Report

Branch: `arena/f718259c-iptv` · Final commit: `20c7e0f` · Base: `1d36693`
Previous report: `PHASE1_CLOSURE_AND_P0_AUDIT_REPORT.md` (Phase 1 P0 closure, verified — not assumed).

**Honesty statement:** every result below carries the command or CI run that produced it and its real exit code. Nothing is claimed as tested unless it ran. **This project is NOT production-ready** — see §9 (device validation is at 0%).

---

## 1. Real completion score

| Phase | Scope | Executed | Score |
|---|---|---|---|
| 1 Repository audit | git, TODO/FIXME, unused/incomplete, architecture, dependencies, prior-report verification | full, local | **100%** |
| 2 Android | architecture/lifecycle/threads review; pairing, trust, reconnect, permission tests; backoff & reconnect-gate hardening | code + CI tests | **80%** (perf/battery = device-blocked, 0%) |
| 3 iOS | Swift tests **actually executed** in CI; concurrency/network/signing review | CI + review | **85%** (device pairing = 0%) |
| 4 Security audit | 16 npm vulns re-classified and fixed where possible; replay/timeout/crypto/storage/input-validation/race checks in code | local + CI | **90%** |
| 5 Reliability | logic-level tests: backoff, reconnect gate, anti-replay, reassembly, deadlines, pairing failure | unit level | **60%** (network conditions/stress/restarts = device, 0%) |
| 6 Automated testing | unit, security, regression, race detection, lint — all with real exit codes; coverage partial | local + CI | **85%** (Kotlin coverage absent) |
| 7 Real device validation | Android/iOS hardware | — | **0% — documented, not claimed** |
| 8 Release engineering | APK, IPA, signing, bundle ids, versioning, checksums, CI/CD | CI + repo cross-checks | **75%** (AAB absent by design decision; install/upgrade = device) |
| 9 Fix & implement | 10-step process per finding | all findings below | **100%** of findings |
| 10 Report | this file | — | done |

**Overall: ~78% of the checklist that does not require physical devices. Device phases: 0%.**

## 2. Commits (Phase 2 session, on top of Phase 1's `6badf3f…f239afb`)

| Commit | Contents |
|---|---|
| `fbab05a` | CI job `ios-tests` (SwiftPM `swift test` on every push); Package.swift excludes 7 iOS-only leaf modules so the platform-neutral core compiles on macOS |
| `e7a6b0b` | Security: esbuild override `0.23.1 → 0.28.2` (clears critical+high npm vulns), lockfile refresh, CRLF fix in `scripts/core/sortStreams.ts` |
| `4c82563` | Reliability: extracted `handshakeBackoffMs`/`handshakeCooldownMs` (was duplicated inline, untested) + 12 assertions |
| `0bf755f` | Security: pure `isReconnectTrusted()` drop-gate + 3 behavior tests; `-cover` flag for Go; `--enable-code-coverage` for Swift; swift test-count annotation |
| `20c7e0f` | Fix swift test flag (`--coverage` → `--enable-code-coverage`, exit 64) |

## 3. Problems found, root causes, fixes, tests

| # | Problem | Root cause | Fix | Test / proof |
|---|---|---|---|---|
| P2-1 | Local branch HEAD reset to base with all work as dirty tree | environment snapshot restore | content verified identical to `origin` (blob-hash all 36 files), mixed `git reset` — zero loss | `git status` clean at `f239afb` |
| P2-2 | `npm test` exit 1 (13 files failed) | `node_modules` absent after workspace restore (excluded from snapshots) | `npm ci --ignore-scripts` | `npm test` **exit 0, 44/44** (×3) |
| P2-3 | npm audit: **16 vulns (1 critical, 1 high, 14 moderate)** | `overrides.esbuild=0.23.1` pinned vulnerable range; typescript-eslint/esbuild chains | override → 0.28.2 + `npm audit fix` | audit now **6 moderate, 0 critical, 0 high** (§6) |
| P2-4 | `npm run lint` exit 1 (17 errors) | `scripts/core/sortStreams.ts` committed with LF; config requires CRLF | `eslint --fix` | `npm run lint` **exit 0** |
| P2-5 | Handshake backoff/cooldown math duplicated in 2 sites, untested — guards pairing brute force | inline formula in handler | extracted pure companion functions, both call sites routed through them | `BydReceiverServerTest`: 2 tests, 12 assertions — **CI green** (run `47307253153`) |
| P2-6 | Unexpected-drop reconnect trust gate (#30) shape-locked but never behavior-tested | logic inline in singleton | top-level pure `isReconnectTrusted(trustStore, device)`; invariant gate updated to match | `TrustedVehiclesStoreTest` +3 tests (stable key, legacy id, fail-closed) — **CI green** (run `47311716563` rerun / `47315395489`) |
| P2-7 | Swift tests never executed anywhere (Phase 1 gap) | no workflow ran them; whole-Core SPM target can't compile on macOS | exclude 7 iOS-only leaf files (zero reverse references, verified) + `ios-tests` job | **"Executed 9 tests, with 0 failures"** annotation, run `47315395489` |
| P2-8 | `swift test --coverage` exit 64 | flag does not exist in SwiftPM | `--enable-code-coverage` | run `47315395489` ios-tests **success (36s)** |
| P2-9 | android run failed on Robolectric fetch (`android-all-instrumented` download) | runner network flake (known) | `gh run rerun --failed`, no code change | rerun **success** |
| P2-10 | macOS jobs cancelled at exactly 15m01s with zero steps | GitHub-hosted macOS arm64 capacity (runner never assigned) | retries; ios-combine moved to ubuntu (packaging-only); documented | see §5 — capacity still intermittent |
| P2-11 | `MirrorOverlayService`/`BydTouchAccessibilityService` not in main manifest | **Non-defect**: standard flavor sets `ENABLE_OVERLAY_AND_TOUCH=false`; all start paths guarded; fullTouch flavor manifest declares both | none needed | verified by reading flavor manifests + guards |
| P2-12 | Release-delivery `SHA256SUMS.txt` says "NO RELEASE ARTIFACTS BUILT… Actions disabled" | stale doc from a pre-CI environment | noted as historical; current path = CI-built checksums | root `SHA256SUMS.txt` ↔ `RELEASE_NOTES.md` hashes **match 4/4** |

## 4. Test inventory — commands and real exit codes

### Local (this sandbox — no JDK/Go/Swift toolchains available)

| Command | Exit |
|---|---|
| `python3 DriveLink/tests/verify_phase1_invariants.py` | **0** (`PHASE 1-11 INVARIANTS PASSED`) |
| `python3 DriveLink/tests/verify_protocol.py` | **0** |
| `python3 DriveLink/tests/verify_isolation.py` | **0** |
| `python3 DriveLink/tests/protocol_consistency_test.py` | **0** |
| `python3 DriveLink/tests/test_ios_signing.py` | **0** |
| `python3 DriveLink/tests/publish_guard_selftest.py` | **0** |
| `node DriveLink/tests/crypto_fuzz_suite.mjs` | **0** |
| `node DriveLink/tests/simulator_ui_wiring.mjs` | **0** |
| `python3 DriveLink/tests/verify_release.py` (full) | **0** |
| `ANDROID_ONLY_RELEASE=1 python3 DriveLink/tests/verify_release.py` | **0** |
| `npm test` (vitest) | **0** — 13 files, **44/44 passed** |
| `npm run lint` (eslint) | **0** (after P2-4) |
| `npm audit` | 6 moderate remaining (was 16 with 1 critical + 1 high) |
| YAML validation of both release workflows | **0** (parse OK) |

### CI — run `47315395489` on `20c7e0f` (push) — **all green**

| Job | Result | Evidence |
|---|---|---|
| verify | ✓ 49s | isolation + protocol + crypto fuzz + `go vet` + `go test -race -cover ./...` + reproducible builds |
| android | ✓ 5m13s | release gate, assemble both flavors, **all unit tests (Kotlin) + lint both projects**, package/SHA-256 verification, debug APKs |
| **ios-tests** | ✓ 36s | **annotation: "Executed 9 tests, with 0 failures"** + coverage artifact |

### CI — dispatch run `47317343075` on `20c7e0f` — release path green

| Job | Result |
|---|---|
| verify | ✓ 1m0s |
| android | ✓ 6m52s |
| ios-standard | ✓ 1m33s (identity literal assertions) |
| ios-free | ✓ 1m41s (identity literal assertions) |
| ios-combine | ✓ 7s (rename + pipefail + sha256sum) |
| ios-tests | ✗ macOS capacity (15m, zero steps) — **proven green on the same commit in `47315395489`** |

No single run had all six jobs green simultaneously because of macOS capacity; the two runs above are complementary on the identical commit `20c7e0f`.

### Earlier Phase 2-session CI runs

| Run | SHA | Result |
|---|---|---|
| `47264315453` | `f239afb` | verify ✓, android ✓ (baseline after Phase 1 report) |
| `47305029931` | `fbab05a` | verify ✓, android ✓, ios-tests ✗ capacity |
| `47307253153` | `4c82563` | verify ✓, android ✓, **ios-tests ✓** (first-ever Swift test execution) |
| `47311716563` | `0bf755f` | verify ✓; android ✗ Robolectric flake → rerun ✓; ios-tests ✗ `--coverage` flag |
| `47315395489` | `20c7e0f` | **all green** (verify, android, ios-tests) |
| `47317343075` | `20c7e0f` | verify/android/ios-standard/ios-free/ios-combine ✓ (ios-tests capacity) |
| `47262644992` | `6af71f6` | (Phase 1 acceptance) all 5 jobs ✓ |

## 5. Phase-by-phase findings

### Phase 1 — Repository audit
- Git: 11 commits `6badf3f…20c7e0f` on `arena/f718259c-iptv`; recovered a branch-pointer reset (P2-1) without loss.
- **TODO/FIXME/HACK/XXX in DriveLink code: 0.**
- Dead API: `SharedTrustedVehiclesStore.trust/isTrusted(fingerprint)` referenced only by its own unit test (test-only surface, P3).
- Architecture: Android single-module Compose app (`app.drivelink.cast`), receiver (`app.drivelink.receiver`), zero-dependency Go simulator (`go.mod` has no requires), Swift SPM core + XcodeGen app. No GlobalScope/runBlocking/raw threads; receivers/callbacks paired; service scopes cancelled in `onDestroy`; ViewModel `onCleared` present.
- Dependencies: AndroidX/Compose/coroutines 1.9.0, Robolectric 4.14.1, JUnit 4.13.2, security-crypto 1.1.0-alpha06; iOS system frameworks only; **DriveLink runtime dependency vulnerabilities: 0**.

### Phase 2 — Android
- Reviews: architecture, lifecycle/memory (register/unregister pairs verified), threads/coroutines (Dispatchers.IO for network, SupervisorJob scopes) — no confirmed defects found beyond Phase 1 P0s.
- Tests in CI: pairing/trust (`ApprovalFlowTest`, `TrustedSenderStoreFlagTest`, `TrustedVehiclesStoreTest` ×7), reconnect (`AutoConnectSsidTest` ×6, new `isReconnectTrusted` ×3, backoff ×2), permissions (`WifiP2pPermissionTest`, SDK-level SSID tests), races (`NsdDiscoveryRaceTest`), state machine (×6), crypto, identity, reassembly/replay (×11).
- **Fixed this phase:** P2-5 (backoff), P2-6 (reconnect gate).
- Performance/battery: thermal/battery-aware code exists (`ThermalPowerManager`, `QualityNegotiator`, `TelemetryMetrics`) but **no measured performance or battery results — requires a device; not executed, not claimed.**

### Phase 3 — iOS
- **Swift tests executed in CI:** 9/9 pass, 0 failures (`47315395489`), with coverage profiling enabled; log artifact `swift-test-log-<sha>`.
- Scope note: the SPM target excludes 7 iOS-only leaf files (PipOverlay, LiveActivity, AutoConnect coordinator/notifications, DirectMirrorSession, HardwareVideoEncoder, BydLiveActivityAttributes) — those compile in the app build (ios-standard/free green) but are **not** unit-tested by `swift test`.
- Concurrency: `@MainActor` across UI + managers, 16 `Task`/continuation sites — reviewed, no confirmed defect.
- Network permissions: `NSLocalNetworkUsageDescription`, `NSBonjourServices` (`_byd-mirror._tcp/_udp`), `NSLocationWhenInUseUsageDescription`, background audio — present. No microphone capture on iOS by design.
- Signing/bundle ids: asserted literally in CI (`app.drivelink.cast.app` / `.free`), cross-checked by `verify_release.py`.
- Compilation is no longer treated as proof of behavior — the 9 behavioral tests are.

### Phase 4 — Security audit (checklist)
| Area | Status | Evidence |
|---|---|---|
| Authentication | PIN + fingerprint identity verifier | `ReceiverIdentityVerifierTest`, `ApprovalFlowTest` |
| Authorization | one-time PIN ≠ persistent trust | Phase 1 P0 #28 + invariants |
| Trust management | stable trustKey + legacy id, fail-closed reconnect gate | `BydDeviceTrustKeyTest`, new gate tests |
| Key management | AndroidKeyStore, EncryptedSharedPreferences + fallback, Keychain | `TrustedVehiclesStoreTest`, code |
| Encryption | ECDH P-256 + AES-GCM (12B nonce, 128-bit tag), HKDF | `ReceiverCryptoTest`, crypto fuzz |
| Fingerprint verification | SHA-256 session fingerprint, SPKI identity | verifier tests |
| Replay protection | 64-packet sliding window + monotonic TCP seq both sides | 5 anti-replay tests + node fuzz |
| Pairing timeout | 10s handshake / 60s confirm + per-frame deadline (#44) | `PairingDeadlineTest` ×5 |
| Secure storage | as key management | above |
| Network security | raw LAN TCP with app-layer crypto (by protocol design), no HTTP cleartext | manifest has no cleartext config |
| Input validation | `MAX_PACKET_BYTES`, seq/len bounds, malformed-fragment rejection | reassembler tests ×5 |
| Race conditions | NSD `servicesLock`, synchronized replay window | `NsdDiscoveryRaceTest` ×3 |
| Dependency vulns | npm 16→6 moderate (0 critical/high); DriveLink runtime 0 | §6 |

### Phase 5 — Reliability testing (what actually ran)
Executed at unit level: handshake backoff & cooldown caps, reconnect trust gate, anti-replay (duplicate/zero/window/reset), fragment reassembly (out-of-order/malformed/memory bounds), pairing deadline & approval failure, session state machine (stale generation, illegal transitions), discovery race.
**Not executed (need real network/devices):** internet loss, weak network, kill/restart app, device reboot, service stress, multi-connection soak, end-to-end pairing on hardware. Documented as untested — no success claimed.

### Phase 6 — Automated testing
Unit ✓ (Kotlin/Go/Swift/JS), security ✓ (invariants + fuzz + crypto tests), regression ✓ (P0 suite), race detection ✓ (`go -race`, JVM concurrency tests), static analysis ✓ (Kotlin lint both projects, eslint 0), coverage: **Go ✓ (−cover in log), Swift ✓ (llvm-prof via `--enable-code-coverage`), Kotlin ✗ (no jacoco configured — gap).**

### Phase 7 — Real device validation
**No physical Android or iOS device and no interactive emulator/simulator session was used.** CI's emulator smoke test runs only for release-signed dispatch builds and was skipped (unsigned mode). All results are **local** or **CI** class only.

### Phase 8 — Release engineering
- APK: standard + fullTouch + receiver built, signed-or-quarantined, verified (package/versions/SHA-256) every CI run ✓.
- IPA: full + free built with literal bundle-id identity gates; combine produces `DriveLink-{Full,Free}.ipa` for publish ✓.
- **AAB: not built anywhere.** Decision: current distribution is sideload APK + GitHub Releases (no Play Store target, no Play signing). Add `bundle*Release` tasks only if Play distribution is chosen — building an unconsumed artifact is not validation.
- Versioning: versionCode 3 = iOS `CFBundleVersion 3`; versionName 1.4.1 = `CFBundleShortVersionString 1.4.1` = tag `v1.4.1` ✓.
- Checksums: root `SHA256SUMS.txt` ↔ `RELEASE_NOTES.md` table **match 4/4**; release assets exist on GitHub (`v1.4.1`, 6 assets). **Binary re-download verification blocked by sandbox network policy** (release-assets host not allowed) — `sha256sum -c` against downloaded binaries not executed here; run on a network-enabled machine to repeat.
- Install/upgrade on devices: **not executed** (device required).
- CI/CD: verify / android / ios-tests on every push; ios builds + combine on dispatch; publish in separate gated workflow ✓.

## 6. Remaining vulnerabilities (npm, re-audited)

| Severity | Count | Packages | Fix status |
|---|---|---|---|
| critical | **0** | — | was 1 (cross-spawn) — fixed |
| high | **0** | — | was 1 (follow-redirects) — fixed |
| moderate | **6** | `glob`, `minimatch`, `@freearhey/core`, `@freearhey/storage-js`, `@iptv-org/sdk`, `m3u-linter` | **no upstream fix exists** — `glob` latest (13.0.7) is itself still vulnerable; `minimatch` has no patched 10.x; chain is playlist tooling (CLI over repo-local files), **not DriveLink runtime**. `m3u-linter` "fix" is a major downgrade (0.4.3→0.3.0) — rejected to avoid breaking the linter config. |

## 7. CI run IDs (complete Phase 2 session)

`47264315453` · `47305029931` · `47307253153` · `47311716563` · **`47315395489 (all green)** · `47317343075` (release jobs green) · plus Phase 1 runs in the previous report (`47262644992` all-green acceptance).

## 8. State summary

- **Android:** CI-green — builds (2 flavors + receiver), all unit tests, lint, release gates, APK verification. Not device-tested.
- **iOS:** CI-green — app builds (standard + free), IPA identity gates, combine packaging; **Swift unit tests 9/9 executed**. Not device-tested.
- **Real devices:** none available/used — 0% (see §7 of Phase 1 report and §5 here).
- **Release validation:** CI artifact pipeline verified end-to-end at `6af71f6` and again at `20c7e0f`; v1.4.1 metadata/checksum cross-checks pass; binary re-hash and install tests pending a network-enabled/device environment.

## 9. Remaining risks (why this is NOT production-ready)

1. **No device validation at all** — pairing, mirroring, reconnect, battery, and permissions behavior on real hardware is unproven in this session.
2. macOS runner capacity is intermittent — ios-tests/ios-standard/ios-free can be cancelled at 15m while waiting for a runner (retries required).
3. Kotlin test coverage tooling absent (jacoco not configured).
4. 6 moderate npm vulnerabilities remain with **no upstream fix** (playlist tooling only).
5. Swift unit tests do not cover the 7 iOS-only leaf modules (they only compile in the app build).
6. No branch protection rules; several non-DriveLink workflows still use floating action tags.
7. AAB/Play packaging and on-device install/upgrade tests not done (documented decision/gap).

**Verdict: DriveLink passes every automated gate available in this environment (local + CI, with recorded exit codes) and has no known critical/high vulnerability — but it must not be declared production-ready until real-device validation is performed.**
