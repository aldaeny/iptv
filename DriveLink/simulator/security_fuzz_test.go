package main

import (
	"crypto/ecdh"
	"crypto/rand"
	"testing"
)

// These targets exercise the actual untrusted-input parsers. A fuzz pass is not
// a proof of cryptographic authenticity or of full protocol-state security.
func FuzzMalformedHandshake(f *testing.F) {
	key, err := ecdh.P256().GenerateKey(rand.Reader)
	if err != nil {
		f.Fatal(err)
	}
	f.Add([]byte{})
	f.Add([]byte{1, 2, 3})
	f.Add(key.PublicKey().Bytes())
	f.Fuzz(func(t *testing.T, packet []byte) {
		if len(packet) > 4096 {
			t.Skip()
		}
		var session CryptoSession
		response, err := session.Handshake(packet)
		if err == nil && len(response) <= 16 {
			t.Fatal("successful handshake has no public key")
		}
		session.Reset()
	})
}

func FuzzIdentityAndFrameParsers(f *testing.F) {
	f.Add([]byte{}, "----")
	f.Add([]byte{1, 0, 1, 0, 0, 1, 0}, "ABCDEF01")
	f.Fuzz(func(t *testing.T, data []byte, fingerprint string) {
		if len(data) > 65536 || len(fingerprint) > 4096 {
			t.Skip()
		}
		_ = verifyDeviceIdentity(data, fingerprint)
		_, _, _, length, ok := parseHeader(data)
		if ok && (length < 0 || length > maxPacketBytes) {
			t.Fatal("parser accepted out-of-range length")
		}
	})
}
