// Test-only ephemeral CA/enrollment and mTLS server for Android instrumentation.
// Everything binds to loopback, all private keys live only in memory, and the
// enrollment endpoint is intentionally NOT suitable for production pairing.
package main

import (
	"bufio"
	"crypto/ecdsa"
	"crypto/elliptic"
	"crypto/rand"
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"crypto/x509"
	"crypto/x509/pkix"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"log"
	"math/big"
	"net"
	"sync"
	"time"
)

const alpn = "drivelink-mtls/1"

type fixture struct {
	ca        *x509.Certificate
	caKey     *ecdsa.PrivateKey
	roots     *x509.CertPool
	mu        sync.RWMutex
	clientPin [32]byte
}

func serial() *big.Int {
	n, err := rand.Int(rand.Reader, new(big.Int).Lsh(big.NewInt(1), 128))
	if err != nil {
		panic(err)
	}
	return n
}

func createFixture() *fixture {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		panic(err)
	}
	template := &x509.Certificate{SerialNumber: serial(), Subject: pkix.Name{CommonName: "Test CA"},
		NotBefore: time.Now().Add(-time.Minute), NotAfter: time.Now().Add(time.Hour),
		IsCA: true, BasicConstraintsValid: true, KeyUsage: x509.KeyUsageCertSign | x509.KeyUsageCRLSign}
	der, err := x509.CreateCertificate(rand.Reader, template, template, &key.PublicKey, key)
	if err != nil {
		panic(err)
	}
	ca, err := x509.ParseCertificate(der)
	if err != nil {
		panic(err)
	}
	pool := x509.NewCertPool()
	pool.AddCert(ca)
	return &fixture{ca: ca, caKey: key, roots: pool}
}

func (f *fixture) issue(pub any, usage x509.ExtKeyUsage, dns string) *x509.Certificate {
	template := &x509.Certificate{SerialNumber: serial(), Subject: pkix.Name{CommonName: dns}, DNSNames: []string{dns},
		NotBefore: time.Now().Add(-time.Minute), NotAfter: time.Now().Add(time.Hour),
		KeyUsage: x509.KeyUsageDigitalSignature, ExtKeyUsage: []x509.ExtKeyUsage{usage}}
	der, err := x509.CreateCertificate(rand.Reader, template, f.ca, pub, f.caKey)
	if err != nil {
		panic(err)
	}
	cert, err := x509.ParseCertificate(der)
	if err != nil {
		panic(err)
	}
	return cert
}

func (f *fixture) receiver() (tls.Certificate, [32]byte) {
	key, err := ecdsa.GenerateKey(elliptic.P256(), rand.Reader)
	if err != nil {
		panic(err)
	}
	cert := f.issue(&key.PublicKey, x509.ExtKeyUsageServerAuth, "drivelink.local")
	return tls.Certificate{Certificate: [][]byte{cert.Raw}, PrivateKey: key}, sha256.Sum256(cert.RawSubjectPublicKeyInfo)
}

// Counts only, never bytes, certificates, pins or key material.
type traceConn struct{ net.Conn }

func (c traceConn) Read(buf []byte) (int, error) {
	n, err := c.Conn.Read(buf)
	log.Printf("test TLS read: bytes=%d error=%v", n, err)
	return n, err
}
func (c traceConn) Write(buf []byte) (int, error) {
	n, err := c.Conn.Write(buf)
	log.Printf("test TLS write: bytes=%d error=%v", n, err)
	return n, err
}

func (f *fixture) serveTLS(listener net.Listener, identity tls.Certificate) {
	config := &tls.Config{MinVersion: tls.VersionTLS13, MaxVersion: tls.VersionTLS13,
		Certificates: []tls.Certificate{identity}, ClientAuth: tls.RequireAndVerifyClientCert, ClientCAs: f.roots,
		NextProtos: []string{alpn}, SessionTicketsDisabled: true,
		VerifyConnection: func(s tls.ConnectionState) error {
			f.mu.RLock()
			pin := f.clientPin
			f.mu.RUnlock()
			if pin == ([32]byte{}) || len(s.VerifiedChains) == 0 || len(s.PeerCertificates) == 0 || s.NegotiatedProtocol != alpn {
				return fmt.Errorf("untrusted client")
			}
			digest := sha256.Sum256(s.PeerCertificates[0].RawSubjectPublicKeyInfo)
			if subtle.ConstantTimeCompare(pin[:], digest[:]) != 1 {
				return fmt.Errorf("client pin mismatch")
			}
			return nil
		}}
	for {
		raw, err := listener.Accept()
		if err != nil {
			return
		}
		go func() {
			defer raw.Close()
			_ = raw.SetDeadline(time.Now().Add(8 * time.Second))
			conn := tls.Server(traceConn{raw}, config)
			if err := conn.Handshake(); err != nil {
				log.Printf("test TLS handshake failed: %v", err)
				return
			}
			log.Printf("test TLS handshake accepted")
			var request [1]byte
			if n, err := conn.Read(request[:]); err == nil && n == 1 && request[0] == 42 {
				_, _ = conn.Write([]byte{43})
			} else if err != nil {
				log.Printf("test TLS connection rejected: %v", err)
			}
		}()
	}
}

func main() {
	f := createFixture()
	identity, pin := f.receiver()
	impostor, _ := f.receiver() // same CA and hostname, different key
	good, err := net.Listen("tcp4", "127.0.0.1:48001")
	if err != nil {
		log.Fatal(err)
	}
	bad, err := net.Listen("tcp4", "127.0.0.1:48002")
	if err != nil {
		log.Fatal(err)
	}
	enrollment, err := net.Listen("tcp4", "127.0.0.1:48000")
	if err != nil {
		log.Fatal(err)
	}
	go f.serveTLS(good, identity)
	go f.serveTLS(bad, impostor)
	log.Print("test fixture ready; loopback only")
	for {
		conn, err := enrollment.Accept()
		if err != nil {
			log.Fatal(err)
		}
		func() {
			defer conn.Close()
			_ = conn.SetDeadline(time.Now().Add(5 * time.Second))
			reader := bufio.NewReaderSize(conn, 4096)
			line, err := reader.ReadString('\n')
			if err != nil || len(line) > 1024 {
				return
			}
			der, err := base64.StdEncoding.DecodeString(line[:len(line)-1])
			if err != nil {
				return
			}
			pub, err := x509.ParsePKIXPublicKey(der)
			if err != nil {
				return
			}
			ec, ok := pub.(*ecdsa.PublicKey)
			if !ok || ec.Curve != elliptic.P256() {
				return
			}
			cert := f.issue(pub, x509.ExtKeyUsageClientAuth, "phone.local")
			clientPin := sha256.Sum256(cert.RawSubjectPublicKeyInfo)
			f.mu.Lock()
			if f.clientPin == ([32]byte{}) {
				f.clientPin = clientPin
			}
			f.mu.Unlock()
			_ = json.NewEncoder(conn).Encode(map[string][]byte{"ca": f.ca.Raw, "client": cert.Raw, "pin": pin[:]})
		}()
	}
}
