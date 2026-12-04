package main

import (
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"math/big"
	"net"
	"testing"
	"time"
)

type testAuthority struct {
	cert *x509.Certificate
	key  *ecdsa.PrivateKey
	pool *x509.CertPool
}

func newTestAuthority(t *testing.T) testAuthority {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(1), Subject: pkix.Name{CommonName: "DriveLink test CA"},
		NotBefore: time.Now().Add(-time.Hour), NotAfter: time.Now().Add(time.Hour),
		IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign,
	}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		t.Fatal(err)
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}
	pool := x509.NewCertPool()
	pool.AddCert(cert)
	return testAuthority{cert, key, pool}
}

func (ca testAuthority) issue(t *testing.T, name string, usage x509.ExtKeyUsage, expired bool) (tls.Certificate, [32]byte) {
	t.Helper()
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	before, after := time.Now().Add(-time.Hour), time.Now().Add(time.Hour)
	if expired {
		before, after = time.Now().Add(-2*time.Hour), time.Now().Add(-time.Hour)
	}
	template := &x509.Certificate{
		SerialNumber: big.NewInt(time.Now().UnixNano()), Subject: pkix.Name{CommonName: name},
		DNSNames: []string{name}, NotBefore: before, NotAfter: after,
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{usage},
	}
	der, err := x509.CreateCertificate(rand.Reader, template, ca.cert, &key.PublicKey, ca.key)
	if err != nil {
		t.Fatal(err)
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		t.Fatal(err)
	}
	return tls.Certificate{Certificate: [][]byte{der}, PrivateKey: key, Leaf: cert}, sha256.Sum256(cert.RawSubjectPublicKeyInfo)
}

func runMutualHandshake(t *testing.T, serverConfig, clientConfig *tls.Config) (tls.ConnectionState, tls.ConnectionState, error, error) {
	t.Helper()
	serverSide, clientSide := net.Pipe()
	_ = serverSide.SetDeadline(time.Now().Add(3 * time.Second))
	_ = clientSide.SetDeadline(time.Now().Add(3 * time.Second))
	server, client := tls.Server(serverSide, serverConfig), tls.Client(clientSide, clientConfig)
	defer serverSide.Close()
	defer clientSide.Close()
	type result struct {
		state tls.ConnectionState
		err   error
	}
	ch := make(chan result, 1)
	go func() {
		err := server.Handshake()
		if err == nil {
			var b [1]byte
			_, err = server.Read(b[:])
		}
		ch <- result{server.ConnectionState(), err}
	}()
	clientErr := client.Handshake()
	if clientErr == nil {
		_, clientErr = client.Write([]byte{1})
	}
	if clientErr != nil {
		clientSide.Close()
	}
	out := <-ch
	return out.state, client.ConnectionState(), out.err, clientErr
}

func TestMutualTLSRejectsRoguePeersAndProducesFreshSessions(t *testing.T) {
	ca := newTestAuthority(t)
	serverID, serverPin := ca.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, false)
	clientID, clientPin := ca.issue(t, "phone.local", x509.ExtKeyUsageClientAuth, false)
	otherServer, _ := ca.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, false)
	otherClient, _ := ca.issue(t, "phone.local", x509.ExtKeyUsageClientAuth, false)
	expiredClient, expiredPin := ca.issue(t, "phone.local", x509.ExtKeyUsageClientAuth, true)
	server, err := mutualTLSServerConfig(serverID, ca.pool, clientPin)
	if err != nil {
		t.Fatal(err)
	}
	client, err := mutualTLSClientConfig(clientID, ca.pool, "drivelink.local", serverPin)
	if err != nil {
		t.Fatal(err)
	}
	serverState, clientState, serverErr, clientErr := runMutualHandshake(t, server, client)
	if serverErr != nil || clientErr != nil {
		t.Fatalf("valid mutual handshake: server=%v client=%v", serverErr, clientErr)
	}
	if serverState.Version != tls.VersionTLS13 || clientState.DidResume || serverState.DidResume {
		t.Fatal("not a fresh TLS 1.3 session")
	}
	first, err := clientState.ExportKeyingMaterial("drivelink-test", nil, 32)
	if err != nil {
		t.Fatal(err)
	}
	_, secondState, serverErr, clientErr := runMutualHandshake(t, server, client)
	if serverErr != nil || clientErr != nil {
		t.Fatal(serverErr, clientErr)
	}
	second, err := secondState.ExportKeyingMaterial("drivelink-test", nil, 32)
	if err != nil {
		t.Fatal(err)
	}
	if string(first) == string(second) || secondState.DidResume {
		t.Fatal("session reused exported key material")
	}

	rogueServer := server.Clone()
	rogueServer.Certificates = []tls.Certificate{otherServer}
	_, _, se, ce := runMutualHandshake(t, rogueServer, client)
	if se == nil && ce == nil {
		t.Fatal("client accepted a server with the wrong pinned key")
	}
	rogueClient := client.Clone()
	rogueClient.Certificates = []tls.Certificate{otherClient}
	_, _, se, ce = runMutualHandshake(t, server, rogueClient)
	if se == nil && ce == nil {
		t.Fatal("receiver accepted a client with the wrong pinned key")
	}
	noClient := client.Clone()
	noClient.Certificates = nil
	_, _, se, ce = runMutualHandshake(t, server, noClient)
	if se == nil && ce == nil {
		t.Fatal("receiver accepted a client without an identity")
	}
	expiredServer, err := mutualTLSServerConfig(serverID, ca.pool, expiredPin)
	if err != nil {
		t.Fatal(err)
	}
	expired := client.Clone()
	expired.Certificates = []tls.Certificate{expiredClient}
	_, _, se, ce = runMutualHandshake(t, expiredServer, expired)
	if se == nil && ce == nil {
		t.Fatal("receiver accepted an expired identity")
	}
	foreignCA := newTestAuthority(t)
	foreignServer, foreignPin := foreignCA.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, false)
	foreignConfig := server.Clone()
	foreignConfig.Certificates = []tls.Certificate{foreignServer}
	pinForeign := client.Clone()
	pinForeign.VerifyConnection = verifyPinnedPeer(foreignPin)
	_, _, se, ce = runMutualHandshake(t, foreignConfig, pinForeign)
	if se == nil && ce == nil {
		t.Fatal("accepted a pinned server without a trusted certificate chain")
	}
	expiredServerID, expiredServerPin := ca.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, true)
	expiredServerConfig := server.Clone()
	expiredServerConfig.Certificates = []tls.Certificate{expiredServerID}
	trustExpired := client.Clone()
	trustExpired.VerifyConnection = verifyPinnedPeer(expiredServerPin)
	_, _, se, ce = runMutualHandshake(t, expiredServerConfig, trustExpired)
	if se == nil && ce == nil {
		t.Fatal("client accepted expired receiver certificate")
	}
	wrongALPN := client.Clone()
	wrongALPN.NextProtos = []string{"legacy"}
	_, _, se, ce = runMutualHandshake(t, server, wrongALPN)
	if se == nil && ce == nil {
		t.Fatal("accepted legacy or missing protocol negotiation")
	}
	oldTLS := client.Clone()
	oldTLS.MinVersion, oldTLS.MaxVersion = tls.VersionTLS12, tls.VersionTLS12
	_, _, se, ce = runMutualHandshake(t, server, oldTLS)
	if se == nil && ce == nil {
		t.Fatal("accepted TLS 1.2 downgrade")
	}
}

func TestMutualTLSConfigurationFailsClosed(t *testing.T) {
	if _, err := parseSPKIPin("bad"); err == nil {
		t.Fatal("accepted invalid pin")
	}
	if _, err := mutualTLSServerConfig(tls.Certificate{}, nil, [32]byte{}); err == nil {
		t.Fatal("accepted empty server configuration")
	}
	if _, err := mutualTLSClientConfig(tls.Certificate{}, nil, "", [32]byte{}); err == nil {
		t.Fatal("accepted empty client configuration")
	}
	t.Setenv("DRIVELINK_SIMULATOR_MTLS", "1")
	t.Setenv("DRIVELINK_TLS_CERT", "")
	t.Setenv("DRIVELINK_TLS_KEY", "")
	if ln, err := controlListener(); err == nil {
		ln.Close()
		t.Fatal("secure mode fell back to legacy")
	}
	t.Setenv("DRIVELINK_DEPLOYMENT_MODE", "production")
	if ln, err := controlListener(); err == nil {
		ln.Close()
		t.Fatal("production mode must remain blocked until key provisioning and revocation exist")
	}
	t.Setenv("DRIVELINK_DEPLOYMENT_MODE", "development")
	t.Setenv("DRIVELINK_SIMULATOR_MTLS", "true")
	if ln, err := controlListener(); err == nil {
		ln.Close()
		t.Fatal("invalid mode silently used legacy")
	}
}
