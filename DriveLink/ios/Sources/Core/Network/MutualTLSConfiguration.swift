import Foundation
import Network
import Security
import CryptoKit

/// A policy for an already provisioned, independently verified peer. It is not
/// an enrollment or key-storage implementation. The app and extension must not
/// construct it from legacy IP/PIN records. Certificate rotation requires a new
/// verified policy. There is no automatic plaintext fallback on failure.
public final class MutualTLSConfiguration: @unchecked Sendable {
    public static let applicationProtocol = "drivelink-mtls/1"
    private let identity: SecIdentity
    private let receiverCA: SecCertificate
    private let receiverCertificateSHA256: Data
    private let serverName: String
    private let expiresAt: Date

    public init(identity: SecIdentity, receiverCA: SecCertificate,
                receiverCertificateSHA256: Data, serverName: String, expiresAt: Date) throws {
        guard receiverCertificateSHA256.count == 32, !serverName.isEmpty, expiresAt > Date() else {
            throw NSError(domain: "app.drivelink.cast.mtls", code: 1,
                          userInfo: [NSLocalizedDescriptionKey: "Missing or expired receiver trust"])
        }
        self.identity = identity
        self.receiverCA = receiverCA
        self.receiverCertificateSHA256 = receiverCertificateSHA256
        self.serverName = serverName
        self.expiresAt = expiresAt
    }

    var isValid: Bool { expiresAt > Date() }

    func makeOptions(queue: DispatchQueue) throws -> NWProtocolTLS.Options {
        guard isValid, let clientIdentity = sec_identity_create(identity) else {
            throw NSError(domain: "app.drivelink.cast.mtls", code: 2,
                          userInfo: [NSLocalizedDescriptionKey: "TLS identity or trust unavailable"])
        }
        let options = NWProtocolTLS.Options()
        let security = options.securityProtocolOptions
        sec_protocol_options_set_min_tls_protocol_version(security, .TLSv13)
        sec_protocol_options_set_max_tls_protocol_version(security, .TLSv13)
        sec_protocol_options_set_local_identity(security, clientIdentity)
        sec_protocol_options_add_tls_application_protocol(security, Self.applicationProtocol)
        sec_protocol_options_set_tls_server_name(security, serverName)
        sec_protocol_options_set_tls_resumption_enabled(security, false)
        sec_protocol_options_set_tls_tickets_enabled(security, false)
        let ca = receiverCA
        let expectedPin = receiverCertificateSHA256
        let name = serverName
        let expiry = expiresAt
        sec_protocol_options_set_verify_block(security, { _, remoteTrust, completion in
            let trust = sec_trust_copy_ref(remoteTrust).takeRetainedValue()
            let policy = SecPolicyCreateSSL(true, name as CFString)
            guard expiry > Date(),
                  SecTrustSetPolicies(trust, policy) == errSecSuccess,
                  SecTrustSetAnchorCertificates(trust, [ca] as CFArray) == errSecSuccess,
                  SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
                  SecTrustEvaluateWithError(trust, nil),
                  let leaf = SecTrustGetCertificateAtIndex(trust, 0) else {
                completion(false)
                return
            }
            let actual = Data(SHA256.hash(data: SecCertificateCopyData(leaf) as Data))
            completion(actual == expectedPin)
        }, queue)
        return options
    }
}

/// Legacy mode is explicit and is not an authenticated receiver identity.
public enum PeerControlSecurity: @unchecked Sendable {
    case legacy
    case mutualTLS(MutualTLSConfiguration)
}
