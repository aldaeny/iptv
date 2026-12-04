import XCTest
@testable import BydMirrorCore

final class BydMirrorCoreTests: XCTestCase {

    private final class MemoryPairingSecrets: PairingSecretStorage {
        var data: Data?
        var failWrites = false
        func read() -> Data? { data }
        func write(_ data: Data) -> Bool {
            if failWrites { return false }
            self.data = data
            return true
        }
        func clear() { data = nil }
    }

    func testInvalidSavedPortsFallBackAndNewSessionClearsConfirmation() throws {
        let suite = "DriveLink.test." + UUID().uuidString
        let prefs = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { prefs.removePersistentDomain(forName: suite) }
        let secrets = MemoryPairingSecrets()
        let store = SharedSessionStore(defaults: prefs, pairingSecrets: secrets, now: { 100 })
        prefs.set(70_000, forKey: "byd.target.controlPort")
        prefs.set(-1, forKey: "byd.target.mediaPort")
        XCTAssertEqual(store.loadTargetEndpoint().controlPort, 47810)
        XCTAssertEqual(store.loadTargetEndpoint().mediaPort, 47811)
        XCTAssertTrue(store.savePairingVerification(pin: "111111", fingerprint: "prior"))
        XCTAssertTrue(store.confirmPairingAndNotify(deviceId: "test", fingerprint: "prior"))
        XCTAssertTrue(store.savePairingVerification(pin: "123456", fingerprint: "current"))
        XCTAssertNil(store.confirmedFingerprint)
        XCTAssertEqual(store.loadPairingVerification()?.pin, "123456")
        XCTAssertNil(prefs.string(forKey: "byd.stream.pairingPin"))
        XCTAssertNil(prefs.string(forKey: "byd.stream.fingerprint"))
        XCTAssertNil(prefs.string(forKey: "drivelink.confirmedFingerprint"))
    }

    func testPairingSecretExpiryMismatchAndStorageFailureFailClosed() throws {
        let suite = "DriveLink.test." + UUID().uuidString
        let prefs = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { prefs.removePersistentDomain(forName: suite) }
        prefs.set("old pin", forKey: "byd.stream.pairingPin")
        prefs.set("old fp", forKey: "byd.stream.fingerprint")
        prefs.set("old confirmation", forKey: "drivelink.confirmedFingerprint")
        let secrets = MemoryPairingSecrets()
        var time: TimeInterval = 100
        let store = SharedSessionStore(defaults: prefs, pairingSecrets: secrets, now: { time })
        XCTAssertNil(prefs.object(forKey: "byd.stream.pairingPin"))
        XCTAssertNil(prefs.object(forKey: "byd.stream.fingerprint"))
        XCTAssertNil(prefs.object(forKey: "drivelink.confirmedFingerprint"))
        XCTAssertTrue(store.savePairingVerification(pin: "123456", fingerprint: "session-a"))
        XCTAssertFalse(store.confirmPairingAndNotify(deviceId: "car", fingerprint: "session-b"))
        XCTAssertNil(store.confirmedFingerprint)
        time = 161
        XCTAssertNil(store.loadPairingVerification())
        XCTAssertFalse(store.confirmPairingAndNotify(deviceId: "car", fingerprint: "session-a"))
        XCTAssertNil(secrets.data)
        time = 200
        secrets.failWrites = true
        XCTAssertFalse(store.savePairingVerification(pin: "123456", fingerprint: "session-c"))
        XCTAssertNil(store.confirmedFingerprint)
        XCTAssertNil(prefs.object(forKey: "byd.stream.pairingPin"))
    }

    func testPairingConfirmationRequiresCurrentSecretAndCanBeCleared() throws {
        let suite = "DriveLink.test." + UUID().uuidString
        let prefs = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { prefs.removePersistentDomain(forName: suite) }
        let secrets = MemoryPairingSecrets()
        let store = SharedSessionStore(defaults: prefs, pairingSecrets: secrets, now: { 200 })
        XCTAssertFalse(store.confirmPairingAndNotify(deviceId: "car", fingerprint: "none"))
        XCTAssertTrue(store.savePairingVerification(pin: "123456", fingerprint: "fp"))
        secrets.failWrites = true
        XCTAssertFalse(store.confirmPairingAndNotify(deviceId: "car", fingerprint: "fp"))
        XCTAssertNil(store.confirmedFingerprint)
        secrets.failWrites = false
        XCTAssertTrue(store.confirmPairingAndNotify(deviceId: "car", fingerprint: "fp"))
        XCTAssertEqual(store.confirmedFingerprint, "fp")
        store.clearPairingVerification()
        XCTAssertNil(store.confirmedFingerprint)
        XCTAssertNil(store.loadPairingVerification())
    }

    func testKeyExchangeAndEncryptedRoundTrip() throws {
        let phoneWrapper = BydProtocolWrapper(crypto: ChannelCryptoManager())
        let bydCrypto = ChannelCryptoManager()

        let phonePub = phoneWrapper.beginKeyExchangePayload()
        let bydPub = bydCrypto.generateEphemeralPublicKey()
        let salt = Data((0..<16).map { UInt8($0) })

        let keyExchangeResp = salt + bydPub
        let phoneFingerprint = try phoneWrapper.completeKeyExchange(responsePayload: keyExchangeResp)
        try bydCrypto.deriveSessionKey(peerPublicKeyData: phonePub, sessionSalt: salt)

        XCTAssertEqual(phoneFingerprint, bydCrypto.sessionFingerprint)

        let rawPayload = Data("BYD-H265-FRAME".utf8)
        let encoded = try phoneWrapper.encodeFrame(
            opcode: .videoNalu,
            rawPayload: rawPayload,
            timestampUs: 12345,
            encrypt: true
        )

        let receiverWrapper = BydProtocolWrapper(crypto: bydCrypto)
        let decoded = try receiverWrapper.decodeFrame(encoded, decrypt: true)

        XCTAssertEqual(decoded.opcode, .videoNalu)
        XCTAssertEqual(decoded.timestampUs, 12345)
        XCTAssertEqual(decoded.payload, rawPayload)
    }

    func testNewSessionRejectsOldFramesAndTamperedHeaders() throws {
        let sender = ChannelCryptoManager()
        let receiver = ChannelCryptoManager()
        func handshake() throws {
            let a = sender.generateEphemeralPublicKey()
            let b = receiver.generateEphemeralPublicKey()
            // Ephemeral ECDH keys are regenerated for each handshake.
            let salt = Data(repeating: 7, count: 16)
            try sender.deriveSessionKey(peerPublicKeyData: b, sessionSalt: salt)
            try receiver.deriveSessionKey(peerPublicKeyData: a, sessionSalt: salt)
        }
        try handshake()
        let aad = Data(repeating: 9, count: 16)
        let old = try sender.encrypt(plaintext: Data("old media".utf8), aadHeader: aad)
        XCTAssertThrowsError(try receiver.decrypt(encryptedPayload: old, aadHeader: Data(repeating: 8, count: 16)))
        sender.reset()
        receiver.reset()
        XCTAssertThrowsError(try receiver.decrypt(encryptedPayload: old, aadHeader: aad))
        try handshake()
        XCTAssertThrowsError(try receiver.decrypt(encryptedPayload: old, aadHeader: aad))
        let fresh = try sender.encrypt(plaintext: Data("new media".utf8), aadHeader: aad)
        XCTAssertEqual(try receiver.decrypt(encryptedPayload: fresh, aadHeader: aad), Data("new media".utf8))
    }

    func testQualityNegotiatorThrottlesWhenThermalCritical() {
        let negotiator = QualityNegotiator()
        let base = DisplayProfile.diLink15_6FHD
        let hot = TelemetryMetrics(rttMs: 90, packetLossPercent: 6.5, thermalLevel: .critical)

        let adapted = negotiator.adaptProfile(base, telemetry: hot)
        XCTAssertEqual(adapted.targetFps, 24)
        XCTAssertEqual(adapted.baseWidth, 1280)
        XCTAssertEqual(adapted.baseHeight, 720)
        XCTAssertLessThan(adapted.bitrateMbps, base.bitrateMbps)
    }

    func testVideoUdpMtuFragmentationProducesValidFragments() throws {
        let wrapper = BydProtocolWrapper(crypto: ChannelCryptoManager())
        let largeNalu = Data(repeating: 0xAB, count: 3000)
        let packets = try wrapper.encodeVideoUdpFrames(
            annexBNalu: largeNalu,
            timestampUs: 999,
            encrypt: false
        )

        XCTAssertEqual(packets.count, 3)
        for (idx, packetData) in packets.enumerated() {
            let decoded = try wrapper.decodeFrame(packetData, decrypt: false)
            XCTAssertEqual(decoded.opcode, .videoNaluFrag)
            XCTAssertEqual(decoded.payload[5], UInt8(idx))
            XCTAssertEqual(decoded.payload[7], 3)
        }
    }

    func testHevcFallbackToH264() throws {
        let wrapper = BydProtocolWrapper(crypto: ChannelCryptoManager())
        
        // Test that session start with HEVC mime type works
        let hevcStart = try wrapper.encodeFrame(
            opcode: .sessionStart,
            rawPayload: Data("video/hevc".utf8),
            encrypt: false
        )
        let hevcDecoded = try wrapper.decodeFrame(hevcStart, decrypt: false)
        XCTAssertEqual(hevcDecoded.opcode, .sessionStart)
        XCTAssertEqual(String(data: hevcDecoded.payload, encoding: .utf8), "video/hevc")
        
        // Test that session start with H264 mime type works
        let h264Start = try wrapper.encodeFrame(
            opcode: .sessionStart,
            rawPayload: Data("video/avc".utf8),
            encrypt: false
        )
        let h264Decoded = try wrapper.decodeFrame(h264Start, decrypt: false)
        XCTAssertEqual(h264Decoded.opcode, .sessionStart)
        XCTAssertEqual(String(data: h264Decoded.payload, encoding: .utf8), "video/avc")
    }

    func testCapabilityRegistryStatesAreExplicit() {
        XCTAssertEqual(CapabilityState.allCases.count, 8)
        let registry = CapabilityRegistry()
        XCTAssertEqual(registry.get(.bydWmpTransport)?.evidence ?? "", CapabilityRegistry.ciBuildEvidence)
        XCTAssertEqual(registry.get(.reverseTouch)?.state, .unsupported)
        XCTAssertEqual(registry.get(.carplay)?.state, .unsupported)
        XCTAssertEqual(registry.get(.androidAuto)?.state, .unsupported)
        XCTAssertTrue(CapabilityState.available.assertsUsable)
        XCTAssertFalse(CapabilityState.notVerified.assertsUsable)
    }

    func testSharedTrustedVehiclesStoreRoundTrip() throws {
        let suite = "DriveLink.trust." + UUID().uuidString
        let prefs = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { prefs.removePersistentDomain(forName: suite) }
        let store = SharedTrustedVehiclesStore(defaults: prefs)
        XCTAssertFalse(store.isTrusted(fingerprint: "abc"))
        store.trust(fingerprint: "abc", displayName: "BYD Phone", nowMs: 1234)
        XCTAssertTrue(store.isTrusted(fingerprint: "ABC"))
        XCTAssertEqual(store.all().count, 1)
        XCTAssertEqual(store.all().first?.pairedAtEpochMs, Int64(1234))
        store.remove(fingerprint: "ABC")
        XCTAssertFalse(store.isTrusted(fingerprint: "abc"))
    }

    func testTrustedVehicleStoreSurvivesAppGroupContainer() {
        let store = KeychainTrustedVehiclesStore()
        let id = "test-" + UUID().uuidString
        defer { store.remove(deviceId: id) }
        store.save(
            TrustedVehicle(
                id: id,
                displayName: "BYD Test",
                fingerprint: "f".uppercased(),
                pairedAtEpoch: 1_700_000_000
            )
        )
        XCTAssertTrue(store.isTrusted(deviceId: id))
        XCTAssertEqual(store.loadAll().first(where: { $0.id == id })?.fingerprint, "not retained")
        store.remove(deviceId: id)
        XCTAssertFalse(store.isTrusted(deviceId: id))
    }

    // #30: the same LAN car is announced with two different discovery ids
    // (Bonjour name vs `beacon-host`); trust must key on the stable host so the
    // flip can never orphan a saved trust entry.
    func testTrustKeyIsStableAcrossDiscoveryIdFlip() {
        let nsd = BydDevice(
            id: "BYD-DiLink-1@192.168.1.5",
            displayName: "BYD-DiLink-1",
            modelName: "BYD DiLink",
            diLinkVersion: "5.0",
            hostAddress: "192.168.1.5",
            transportType: .lanBonjour
        )
        let beacon = BydDevice(
            id: "beacon-192.168.1.5",
            displayName: "BYD DiLink",
            modelName: "BYD DiLink",
            diLinkVersion: "5.0",
            hostAddress: "192.168.1.5",
            transportType: .lanBonjour
        )
        XCTAssertEqual(nsd.trustKey, "192.168.1.5")
        XCTAssertEqual(nsd.trustKey, beacon.trustKey)

        // AWDL peers share the GO address — their trust key must stay the MAC.
        let p2p = BydDevice(
            id: "aa:bb:cc:dd:ee:ff",
            displayName: "Display",
            modelName: "DiLink",
            diLinkVersion: "5.0",
            hostAddress: "192.168.49.1",
            transportType: .peerToPeerAWDL
        )
        XCTAssertEqual(p2p.trustKey, "aa:bb:cc:dd:ee:ff")
    }
}
