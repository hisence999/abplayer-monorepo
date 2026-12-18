package syncpush

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"testing"
	"time"
)

func TestValidateExternalOrigin(t *testing.T) {
	cases := []struct {
		raw  string
		want string
		ok   bool
	}{
		{"http://192.168.1.10:8080", "http://192.168.1.10:8080", true},
		{"https://media.example.com/", "https://media.example.com", true},
		{"10.0.0.5:8080", "http://10.0.0.5:8080", true},
		{"HTTP://LocalHost:8080/", "http://LocalHost:8080", true},
		{"http://user:pass@10.0.0.5:8080", "", false},
		{"http://10.0.0.5:8080/api", "", false},
		{"http://10.0.0.5:8080?x=1", "", false},
		{"ftp://10.0.0.5:21", "", false},
		{"", "", false},
	}
	for _, tc := range cases {
		got, ok := ValidateExternalOrigin(tc.raw)
		if ok != tc.ok || got != tc.want {
			t.Fatalf("ValidateExternalOrigin(%q) = (%q, %v), want (%q, %v)", tc.raw, got, ok, tc.want, tc.ok)
		}
	}
	if !IsLoopbackOrigin("http://127.0.0.1:8080") || !IsLoopbackOrigin("http://localhost:8080") || IsLoopbackOrigin("http://192.168.1.2:8080") {
		t.Fatalf("unexpected loopback classification")
	}
}

func TestProbeExternalSourcePasswordAndBearer(t *testing.T) {
	mux := http.NewServeMux()
	mux.HandleFunc("/login", func(w http.ResponseWriter, r *http.Request) {
		var body struct{ Password string }
		_ = json.NewDecoder(r.Body).Decode(&body)
		if body.Password != "s3cr3t" {
			http.Error(w, "bad", http.StatusUnauthorized)
			return
		}
		http.SetCookie(w, &http.Cookie{Name: "gw_session", Value: "tok123", Path: "/"})
		w.WriteHeader(http.StatusNoContent)
	})
	mux.HandleFunc("/api/v1/health", func(w http.ResponseWriter, r *http.Request) {
		ck, _ := r.Cookie("gw_session")
		if r.Header.Get("Authorization") != "Bearer tok-b" && (ck == nil || ck.Value != "tok123") {
			http.Error(w, "unauth", http.StatusUnauthorized)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"ok":true,"version":"tvcore-1"}`))
	})
	srv := httptest.NewServer(mux)
	defer srv.Close()

	ver, err := ProbeExternalSource(context.Background(), srv.URL, "password", "s3cr3t")
	if err != nil || ver != "tvcore-1" {
		t.Fatalf("password probe failed: ver=%q err=%v", ver, err)
	}
	if _, err := ProbeExternalSource(context.Background(), srv.URL, "password", "wrong"); err == nil {
		t.Fatalf("expected error for wrong password")
	}
	ver, err = ProbeExternalSource(context.Background(), srv.URL, "bearer", "tok-b")
	if err != nil || ver != "tvcore-1" {
		t.Fatalf("bearer probe failed: ver=%q err=%v", ver, err)
	}
}

func TestExternalSourceSecretRoundTrip(t *testing.T) {
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	if err := SaveExternalSourceSecret("http://192.168.1.9:8080/", "secret-val"); err != nil {
		t.Fatalf("save failed: %v", err)
	}
	got, err := LoadExternalSourceSecret()
	if err != nil || got.Origin != "http://192.168.1.9:8080" || got.Secret != "secret-val" {
		t.Fatalf("load mismatch: %+v err=%v", got, err)
	}
	if err := ClearExternalSourceSecret(); err != nil {
		t.Fatalf("clear failed: %v", err)
	}
	got, err = LoadExternalSourceSecret()
	if err != nil || got.Secret != "" {
		t.Fatalf("expected empty after clear: %+v err=%v", got, err)
	}
}

func TestPairingExternalSourceAckValidation(t *testing.T) {
	sess, err := StartPairing("127.0.0.1", "127.0.0.1", ConfigPayload{
		DesktopID:       "550e8400-e29b-41d4-a716-446655440000",
		DesktopName:     "Test PC",
		ExtSourceOrigin: "http://192.168.1.9:8080",
		ExtSourceAuth:   "password",
		ExtSourceSecret: "pw",
	}, 5*time.Second)
	if err != nil {
		t.Fatalf("StartPairing external-only failed: %v", err)
	}
	defer sess.Close()

	// Consume /pair
	base := fmt.Sprintf("http://127.0.0.1:%d", sess.Port)
	req, _ := http.NewRequest(http.MethodGet, base+"/pair", nil)
	req.Header.Set("X-Pair-Token", sess.Code)
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("pair fetch failed: %v %v", resp, err)
	}
	resp.Body.Close()

	// Missing external_source in ack must be rejected when requested.
	badAck, _ := json.Marshal(map[string]any{
		"protocol_version": 2,
		"session_id":       sess.SessionID,
		"desktop_id":       "550e8400-e29b-41d4-a716-446655440000",
		"desktop_name":     "Test PC",
		"status":           "applied",
		"ok":               true,
		"results":          map[string]any{},
	})
	ar, _ := http.NewRequest(http.MethodPost, base+"/ack", bytes.NewReader(badAck))
	ar.Header.Set("X-Pair-Token", sess.Code)
	aresp, err := http.DefaultClient.Do(ar)
	if err != nil || aresp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for missing external_source ack, got %v %v", aresp, err)
	}
	aresp.Body.Close()

	// Valid external_source ack on a fresh session succeeds.
	sess2, err := StartPairing("127.0.0.1", "127.0.0.1", ConfigPayload{
		DesktopID:       "550e8400-e29b-41d4-a716-446655440000",
		DesktopName:     "Test PC",
		ExtSourceOrigin: "http://192.168.1.9:8080",
		ExtSourceAuth:   "password",
		ExtSourceSecret: "pw",
	}, 5*time.Second)
	if err != nil {
		t.Fatalf("StartPairing 2 failed: %v", err)
	}
	defer sess2.Close()
	base2 := fmt.Sprintf("http://127.0.0.1:%d", sess2.Port)
	req2, _ := http.NewRequest(http.MethodGet, base2+"/pair", nil)
	req2.Header.Set("X-Pair-Token", sess2.Code)
	r2, err := http.DefaultClient.Do(req2)
	if err != nil || r2.StatusCode != http.StatusOK {
		t.Fatalf("pair2 fetch failed: %v %v", r2, err)
	}
	r2.Body.Close()
	goodAck, _ := json.Marshal(map[string]any{
		"protocol_version": 2,
		"session_id":       sess2.SessionID,
		"desktop_id":       "550e8400-e29b-41d4-a716-446655440000",
		"desktop_name":     "Test PC",
		"status":           "applied",
		"ok":               true,
		"results": map[string]any{
			"external_source": map[string]any{"requested": true, "saved": true, "verified": true, "message": ""},
		},
	})
	ar2, _ := http.NewRequest(http.MethodPost, base2+"/ack", bytes.NewReader(goodAck))
	ar2.Header.Set("X-Pair-Token", sess2.Code)
	aresp2, err := http.DefaultClient.Do(ar2)
	if err != nil || aresp2.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for valid external_source ack, got %v %v", aresp2, err)
	}
	aresp2.Body.Close()
}
