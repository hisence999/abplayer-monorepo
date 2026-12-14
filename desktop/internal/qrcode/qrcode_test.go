package qrcode

import (
	"strings"
	"testing"
)

func TestEncodeVersionsAndPatterns(t *testing.T) {
	samples := []string{
		"hello",
		"abplayer-dist://config?url=http%3A%2F%2F127.0.0.1%3A54321%2Fpair&code=0123456789abcdef0123456789abcdef",
		"https://passport.bilibili.com/h5-app/passport/login/scan?navhide=1&qrcode_key=0123456789abcdef0123456789abcdef",
		strings.Repeat("A", 260), // Version 10
	}
	for _, s := range samples {
		m, err := Encode(s)
		if err != nil {
			t.Fatalf("Encode(%d bytes) failed: %v", len(s), err)
		}
		if m.Size != 17+4*m.Version {
			t.Fatalf("unexpected size %d for version %d", m.Size, m.Version)
		}
		// Top-left finder center (3,3) and dark module (8, size-8) must be dark
		if !m.At(3, 3) || !m.At(m.Size-4, 3) || !m.At(3, m.Size-4) {
			t.Fatalf("finder pattern center missing for version %d", m.Version)
		}
		if !m.At(8, m.Size-8) {
			t.Fatalf("mandatory dark module missing for version %d", m.Version)
		}
	}
	if _, err := Encode(""); err == nil {
		t.Fatal("expected error for empty payload")
	}
	if _, err := Encode(strings.Repeat("Z", 300)); err == nil {
		t.Fatal("expected error for oversized payload")
	}
}
