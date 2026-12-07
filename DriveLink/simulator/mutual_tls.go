package main

// Opt-in experimental transport: TLS 1.3 mutual certificate authentication.
// Production mobile senders do not yet implement it; the legacy transport must
// never be mistaken for this mode. Trust must be provisioned out of band.
import (
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"errors"
	"fmt"
	"net"
	"os"
)

const mutualTLSALPN = "drivelink-mtls/1"

func parseSPKIPin(text string) ([32]byte, error) {
	var pin [32]byte
	decoded, err := hex.DecodeString(text)
	if err != nil || len(decoded) != len(pin) {
		return pin, errors.New("expected a 32-byte SHA-256 SPKI pin encoded as 64 hex characters")
	}
	copy(pin[:], decoded)
	return pin, nil
}

// Standard certificate-chain, validity and usage verification runs BEFORE this
// callback. A CA-issued but different device must still fail the explicit pin.
func verifyPinnedPeer(pin [32]byte) func(tls.ConnectionState) error {
	return func(state tls.ConnectionState) error {
		if state.Version != tls.VersionTLS13 || state.NegotiatedProtocol != mutualTLSALPN ||
			len(state.VerifiedChains) == 0 || len(state.PeerCertificates) == 0 {
			return errors.New("TLS version, protocol or verified peer missing")
		}
		digest := sha256.Sum256(state.PeerCertificates[0].RawSubjectPublicKeyInfo)
		if subtle.ConstantTimeCompare(pin[:], digest[:]) != 1 {
			return errors.New("peer identity pin mismatch")
		}
		return nil
	}
}

func mutualTLSServerConfig(identity tls.Certificate, trustedClientCA *x509.CertPool, clientPin [32]byte) (*tls.Config, error) {
	if len(identity.Certificate) == 0 || identity.PrivateKey == nil || trustedClientCA == nil || clientPin == ([32]byte{}) {
		return nil, errors.New("server identity, client CA and client pin are required")
	}
	return &tls.Config{
		MinVersion:             tls.VersionTLS13,
		MaxVersion:             tls.VersionTLS13,
		Certificates:           []tls.Certificate{identity},
		ClientAuth:             tls.RequireAndVerifyClientCert,
		ClientCAs:              trustedClientCA,
		NextProtos:             []string{mutualTLSALPN},
		SessionTicketsDisabled: true,
		VerifyConnection:       verifyPinnedPeer(clientPin),
	}, nil
}

// Client helper is currently exercised by Go integration tests. Android and
// iOS have not yet implemented this transport and must not silently downgrade.
func mutualTLSClientConfig(identity tls.Certificate, trustedServerCA *x509.CertPool, serverName string, serverPin [32]byte) (*tls.Config, error) {
	if len(identity.Certificate) == 0 || identity.PrivateKey == nil || trustedServerCA == nil || serverName == "" || serverPin == ([32]byte{}) {
		return nil, errors.New("client identity, server CA, server name and server pin are required")
	}
	return &tls.Config{
		MinVersion:             tls.VersionTLS13,
		MaxVersion:             tls.VersionTLS13,
		Certificates:           []tls.Certificate{identity},
		RootCAs:                trustedServerCA,
		ServerName:             serverName,
		NextProtos:             []string{mutualTLSALPN},
		SessionTicketsDisabled: true,
		VerifyConnection:       verifyPinnedPeer(serverPin),
	}, nil
}

// An explicit secure-mode request is fail-closed: configuration errors never
// start a legacy listener. Never ship private keys or trust material in Git.
func controlListener() (net.Listener, error) {
	var config *tls.Config
	deployment := os.Getenv("DRIVELINK_DEPLOYMENT_MODE")
	// The simulator has no secure key provisioning or revocation service yet.
	// Refuse a production label rather than accidentally enabling legacy mode.
	if deployment != "" && deployment != "development" {
		return nil, errors.New("only development mode is implemented; production is unavailable")
	}
	mode := os.Getenv("DRIVELINK_SIMULATOR_MTLS")
	if mode != "" && mode != "1" {
		return nil, errors.New("DRIVELINK_SIMULATOR_MTLS must be unset or 1")
	}
	if mode == "1" {
		identity, err := tls.LoadX509KeyPair(os.Getenv("DRIVELINK_TLS_CERT"), os.Getenv("DRIVELINK_TLS_KEY"))
		if err != nil {
			return nil, fmt.Errorf("load TLS identity: %w", err)
		}
		pem, err := os.ReadFile(os.Getenv("DRIVELINK_TLS_CLIENT_CA"))
		if err != nil {
			return nil, fmt.Errorf("load TLS client trust: %w", err)
		}
		roots := x509.NewCertPool()
		if !roots.AppendCertsFromPEM(pem) {
			return nil, errors.New("invalid TLS client CA")
		}
		pin, err := parseSPKIPin(os.Getenv("DRIVELINK_TLS_CLIENT_SPKI_SHA256"))
		if err != nil {
			return nil, err
		}
		config, err = mutualTLSServerConfig(identity, roots, pin)
		if err != nil {
			return nil, err
		}
	}
	listener, err := net.Listen("tcp4", fmt.Sprintf(":%d", controlPort))
	if err != nil {
		return nil, err
	}
	if config != nil {
		return tls.NewListener(listener, config), nil
	}
	return listener, nil
}
