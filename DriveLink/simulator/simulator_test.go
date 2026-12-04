package main

import (
	"bytes"
	"crypto/aes"
	"crypto/cipher"
	"crypto/ecdh"
	"crypto/rand"
	"crypto/sha256"
	"crypto/x509"
	"encoding/binary"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http/httptest"
	"testing"
	"time"
)

func TestHandshakeRawX963AndSpki(t *testing.T) {
	curve := ecdh.P256()

	// 1. iOS-style raw 65-byte X9.63 peer key
	iosPriv, err := curve.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	var sim CryptoSession
	resp, err := sim.Handshake(iosPriv.PublicKey().Bytes())
	if err != nil {
		t.Fatalf("X9.63 handshake failed: %v", err)
	}
	if sim.IsActive() {
		t.Fatal("crypto must stay inactive until KEY_EXCHANGE_RESP is sent in plaintext")
	}
	sim.Activate()
	if len(resp) != 16+65 {
		t.Fatalf("expected 81 bytes for X9.63 response, got %d", len(resp))
	}
	salt := resp[:16]
	serverPub, err := curve.NewPublicKey(resp[16:])
	if err != nil {
		t.Fatal(err)
	}
	shared, err := iosPriv.ECDH(serverPub)
	if err != nil {
		t.Fatal(err)
	}
	derived := hkdfSHA256(shared, salt, []byte(kdfInfo), 32)
	sum := sha256.Sum256(derived)
	expectedPin := fmt.Sprintf("%06d", ((int(sum[0]&0x7F)<<16)|(int(sum[1])<<8)|int(sum[2]))%1000000)
	gotPin, _ := sim.Info()
	if gotPin != expectedPin {
		t.Fatalf("PIN mismatch: got %s want %s", gotPin, expectedPin)
	}

	aad := []byte("0123456789ABCDEF")
	plain := []byte("HELLO-BYD-SIM")
	enc, err := sim.Encrypt(plain, aad)
	if err != nil {
		t.Fatal(err)
	}
	blk, _ := aes.NewCipher(derived)
	gcm, _ := cipher.NewGCM(blk)
	dec, err := gcm.Open(nil, enc[:gcmNonceSize], enc[gcmNonceSize:], aad)
	if err != nil || !bytes.Equal(dec, plain) {
		t.Fatalf("AES-GCM mismatch: err=%v dec=%q", err, dec)
	}

	// Empty 0-byte control payload roundtrip (28B wire ciphertext)
	emptyEnc, err := sim.Encrypt(nil, aad)
	if err != nil || len(emptyEnc) != encOverhead {
		t.Fatalf("empty encrypt failed: len=%d err=%v", len(emptyEnc), err)
	}
	emptyDec, err := sim.Decrypt(emptyEnc, aad)
	if err != nil || len(emptyDec) != 0 {
		t.Fatalf("empty decrypt failed: len=%d err=%v", len(emptyDec), err)
	}

	// 2. Android-style X.509 SPKI peer key
	andPriv, err := curve.GenerateKey(rand.Reader)
	if err != nil {
		t.Fatal(err)
	}
	spkiBytes, err := x509.MarshalPKIXPublicKey(andPriv.PublicKey())
	if err != nil {
		t.Fatal(err)
	}
	sim.Reset()
	resp2, err := sim.Handshake(spkiBytes)
	if err != nil {
		t.Fatalf("SPKI handshake failed: %v", err)
	}
	if len(resp2) <= 16+65 {
		t.Fatalf("expected SPKI response > 81 bytes, got %d", len(resp2))
	}
}

func TestFrameReassemblerOutOfOrder(t *testing.T) {
	r := NewFrameReassembler()
	makeFrag := func(id uint32, idx, total uint16, body []byte) []byte {
		b := make([]byte, 8+len(body))
		binary.BigEndian.PutUint32(b[0:4], id)
		binary.BigEndian.PutUint16(b[4:6], idx)
		binary.BigEndian.PutUint16(b[6:8], total)
		copy(b[8:], body)
		return b
	}

	if out := r.Push(makeFrag(7, 2, 3, []byte("CCC"))); out != nil {
		t.Fatal("expected nil before all fragments arrive")
	}
	if out := r.Push(makeFrag(7, 0, 3, []byte("AAA"))); out != nil {
		t.Fatal("expected nil before all fragments arrive")
	}
	full := r.Push(makeFrag(7, 1, 3, []byte("BBB")))
	if string(full) != "AAABBBCCC" {
		t.Fatalf("unexpected reassembled frame: %q", full)
	}
}

func TestAntiReplayWindowRejectsDuplicatesAndOldPackets(t *testing.T) {
	var w AntiReplayWindow
	if w.Accept(0) {
		t.Fatal("seq 0 must be rejected")
	}
	if !w.Accept(1) || !w.Accept(3) || !w.Accept(2) {
		t.Fatal("in-window out-of-order packets should be accepted")
	}
	if w.Accept(2) || w.Accept(3) {
		t.Fatal("duplicate packets inside window must be rejected")
	}
	if !w.Accept(100) {
		t.Fatal("advancing window must succeed")
	}
	if w.Accept(10) {
		t.Fatal("packet older than 64-packet window must be rejected")
	}
}

func TestTouchUIRequiresLocalOrigin(t *testing.T) {
	req := httptest.NewRequest("GET", "http://127.0.0.1:47812/ws", nil)
	req.Header.Set("Origin", "http://"+req.Host)
	if !localBrowser(req) {
		t.Fatal("local page rejected")
	}
	req.Header.Set("Origin", "http://other.invalid")
	if localBrowser(req) {
		t.Fatal("unrelated page accepted")
	}
}

func TestRekeyReportsUnsupported(t *testing.T) {
	var s CryptoSession
	err := s.Rekey([]byte("salt"))
	if err == nil {
		t.Fatal("Rekey must report that the protocol has no rekey opcode instead of silently succeeding")
	}
	// Callers must be able to detect the unsupported operation with errors.Is
	// and read an actionable message (reconnect instead of pretending to rotate).
	if !errors.Is(err, errRekeyUnsupported) {
		t.Fatalf("Rekey must return the documented errRekeyUnsupported sentinel, got: %v", err)
	}
	if want := "rekey unsupported"; len(err.Error()) < len(want) || err.Error()[:len(want)] != want {
		t.Fatalf("Rekey error must start with %q for callers, got: %q", want, err.Error())
	}
	// The failed call must leave session state untouched — no lock, no rotation,
	// no activation on a zero-value or live session.
	if s.IsSessionActive() {
		t.Fatal("failed Rekey must not mark the session active")
	}
	if s.IsActive() {
		t.Fatal("failed Rekey must not activate encryption")
	}
}

// A tick queued behind teardown must never restore a stale streaming state.
func TestQoSTickCannotResurrectEndedSession(t *testing.T) {
	s := NewSimulatorServer()
	server, peer := net.Pipe()
	defer server.Close()
	defer peer.Close()
	s.tcpOutMu.Lock()
	s.tcpOut = server
	s.crypto.mu.Lock()
	s.crypto.active = true
	s.crypto.mu.Unlock()
	s.broadcastJSON(UIState{State: "streaming"})
	s.tcpOut = nil
	s.crypto.Reset()
	s.broadcastJSON(UIState{State: "waiting"})
	result := make(chan bool, 1)
	go func() { result <- s.publishQoSIfCurrent(server, 30) }()
	s.tcpOutMu.Unlock()
	if <-result {
		t.Fatal("stale QoS update was published after teardown")
	}
	s.stateMu.RLock()
	state := s.uiState.State
	s.stateMu.RUnlock()
	if state != "waiting" {
		t.Fatalf("ended session resurrected: %s", state)
	}
}

func TestControlWriteFailureClosesBrokenConnection(t *testing.T) {
	s := NewSimulatorServer()
	server, peer := net.Pipe()
	defer server.Close()
	_ = peer.Close()
	s.tcpOut = server
	s.sendControl(server, opHeartbeatPong, nil)
	_, err := server.Read(make([]byte, 1))
	if !errors.Is(err, io.ErrClosedPipe) {
		t.Fatalf("failed control write must close local connection, got %v", err)
	}
}

func TestStaleConnectionCannotSendControl(t *testing.T) {
	s := NewSimulatorServer()
	old, oldPeer := net.Pipe()
	current, currentPeer := net.Pipe()
	defer old.Close()
	defer oldPeer.Close()
	defer current.Close()
	defer currentPeer.Close()
	s.tcpOut = current
	s.sendControl(old, opHeartbeatPong, nil)
	if seq := s.outSeq.Load(); seq != 0 {
		t.Fatalf("stale connection advanced current sequence: %d", seq)
	}
}

func TestSessionHeaderTimeoutAndDeadlineRefresh(t *testing.T) {
	server, peer := net.Pipe()
	defer server.Close()
	defer peer.Close()
	// Receiving one frame must permit a fresh inactivity window for the next.
	go func() { _, _ = peer.Write([]byte{42}) }()
	hdr := make([]byte, 1)
	if err := readSessionHeader(server, hdr, true, 250*time.Millisecond); err != nil || hdr[0] != 42 {
		t.Fatalf("active header failed: byte=%d err=%v", hdr[0], err)
	}
	err := readSessionHeader(server, hdr, true, 25*time.Millisecond)
	if netErr, ok := err.(net.Error); !ok || !netErr.Timeout() {
		t.Fatalf("silent peer should time out, got %v", err)
	}
}
