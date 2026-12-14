package crypto

import (
	"bytes"
	"runtime"
	"testing"
)

func TestDPAPIRoundTrip(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("DPAPI test requires Windows")
	}
	secret := []byte(`{"cookie_header":"sample=value"}`)
	enc, err := Protect(secret)
	if err != nil {
		t.Fatalf("Protect failed: %v", err)
	}
	if bytes.Contains(enc, secret) {
		t.Fatal("ciphertext must not contain plaintext")
	}
	dec, err := Unprotect(enc)
	if err != nil {
		t.Fatalf("Unprotect failed: %v", err)
	}
	if !bytes.Equal(dec, secret) {
		t.Fatalf("decrypted mismatch: got %q", string(dec))
	}
}
