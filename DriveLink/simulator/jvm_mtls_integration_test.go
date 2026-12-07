package main

import (
	"bytes"
	"context"
	"crypto/tls"
	"crypto/x509"
	"encoding/base64"
	"fmt"
	"io"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// Runs the *actual Android sender TLS socket factory* against a Go TLS 1.3
// listener. This is JSSE on a desktop JVM, NOT Android Keystore/instrumentation.
// The harness receives fresh test keys via stdin and keeps them in memory.
func TestJvmSenderInteroperatesWithGoMutualTLS(t *testing.T) {
	classes := os.Getenv("DRIVELINK_MTLS_JAVA_TEST_CLASSES")
	if classes == "" {
		t.Skip("compile JVM harness and set DRIVELINK_MTLS_JAVA_TEST_CLASSES")
	}
	if !filepath.IsAbs(classes) {
		t.Fatal("test class path must be absolute")
	}
	ca := newTestAuthority(t)
	serverID, serverPin := ca.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, false)
	clientID, clientPin := ca.issue(t, "phone.local", x509.ExtKeyUsageClientAuth, false)
	otherPinnedServer, _ := ca.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, false)
	rogueClient, _ := ca.issue(t, "phone.local", x509.ExtKeyUsageClientAuth, false)
	expiredServer, expiredServerPin := ca.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, true)
	otherCA := newTestAuthority(t)
	otherServer, otherServerPin := otherCA.issue(t, "drivelink.local", x509.ExtKeyUsageServerAuth, false)

	tests := []struct {
		name        string
		server      tls.Certificate
		client      tls.Certificate
		serverPin   [32]byte
		serverName  string
		expires     time.Time
		oldTLS      bool
		wantSuccess bool
	}{
		{"valid identities", serverID, clientID, serverPin, "drivelink.local", time.Now().Add(time.Hour), false, true},
		{"server key substituted", otherPinnedServer, clientID, serverPin, "drivelink.local", time.Now().Add(time.Hour), false, false},
		{"untrusted server CA", otherServer, clientID, otherServerPin, "drivelink.local", time.Now().Add(time.Hour), false, false},
		{"wrong host", serverID, clientID, serverPin, "wrong.local", time.Now().Add(time.Hour), false, false},
		{"untrusted sender key", serverID, rogueClient, serverPin, "drivelink.local", time.Now().Add(time.Hour), false, false},
		{"expired receiver certificate", expiredServer, clientID, expiredServerPin, "drivelink.local", time.Now().Add(time.Hour), false, false},
		{"expired trust", serverID, clientID, serverPin, "drivelink.local", time.Now().Add(-time.Hour), false, false},
		{"TLS 1.2 downgrade", serverID, clientID, serverPin, "drivelink.local", time.Now().Add(time.Hour), true, false},
	}
	for _, tc := range tests {
		t.Run(tc.name, func(t *testing.T) {
			config, err := mutualTLSServerConfig(tc.server, ca.pool, clientPin)
			if err != nil {
				t.Fatal(err)
			}
			if tc.oldTLS {
				config.MinVersion, config.MaxVersion = tls.VersionTLS12, tls.VersionTLS12
			}
			ln, err := net.Listen("tcp4", "127.0.0.1:0")
			if err != nil {
				t.Fatal(err)
			}
			defer ln.Close()
			done := make(chan error, 1)
			go func() {
				raw, err := ln.Accept()
				if err != nil {
					done <- err
					return
				}
				defer raw.Close()
				_ = raw.SetDeadline(time.Now().Add(6 * time.Second))
				conn := tls.Server(raw, config)
				if err = conn.Handshake(); err == nil {
					var b [1]byte
					_, err = io.ReadFull(conn, b[:])
					if err == nil && b[0] != 42 {
						err = fmt.Errorf("bad application byte")
					}
					if err == nil {
						_, err = conn.Write([]byte{43})
					}
				}
				done <- err
			}()
			private, err := x509.MarshalPKCS8PrivateKey(tc.client.PrivateKey)
			if err != nil {
				t.Fatal(err)
			}
			b64 := base64.StdEncoding.EncodeToString
			input := strings.Join([]string{b64(private), b64(tc.client.Certificate[0]), b64(ca.cert.Raw), b64(tc.serverPin[:]), tc.serverName, fmt.Sprint(tc.expires.UnixMilli())}, "\n") + "\n"
			ctx, cancel := context.WithTimeout(context.Background(), 9*time.Second)
			defer cancel()
			cmd := exec.CommandContext(ctx, "java", "-cp", classes, "app.drivelink.cast.core.transport.MutualTlsInteropHarness", fmt.Sprint(ln.Addr().(*net.TCPAddr).Port))
			cmd.Stdin = strings.NewReader(input)
			var output bytes.Buffer
			cmd.Stdout, cmd.Stderr = &output, &output
			clientErr := cmd.Run()
			_ = ln.Close()
			serverErr := <-done
			if ctx.Err() != nil {
				t.Fatalf("JVM timed out: %v", ctx.Err())
			}
			if tc.wantSuccess && (clientErr != nil || serverErr != nil) {
				t.Fatalf("valid connection failed: JVM=%v Go=%v output=%s", clientErr, serverErr, output.String())
			}
			if !tc.wantSuccess && clientErr == nil {
				t.Fatalf("unsafe connection unexpectedly succeeded: Go=%v output=%s", serverErr, output.String())
			}
		})
	}
}
