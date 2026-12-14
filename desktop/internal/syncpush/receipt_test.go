package syncpush

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"ab-player-desktop/internal/config"
)

func testPair(t *testing.T, ttl time.Duration) *PairingSession {
	t.Helper()
	s, err := StartPairing("127.0.0.1", "127.0.0.1", ConfigPayload{DesktopID: config.NewUUID(), DesktopName: "test", AvmOrigin: "http://localhost:18770", BilibiliCookie: "test=invalid"}, ttl)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(s.Close)
	return s
}

func TestAckValidation(t *testing.T) {
	s := testPair(t, 5*time.Second)
	if !strings.HasPrefix(s.DeepLink, "abplayer-dist://config?url=") || !strings.Contains(s.DeepLink, "&code="+s.Code) {
		t.Fatal("incorrect distribution link")
	}
	ok := ItemResult{Requested: true, Saved: true, Verified: true}
	good := AckResult{ProtocolVersion: 2, DesktopID: s.desktopID, DesktopName: "test", SessionID: s.SessionID, OK: true, Status: "applied", Results: Results{Avm: ok, Bilibili: ok}}
	for _, tc := range []struct {
		status string
		change func(*AckResult)
	}{
		{"applied", func(a *AckResult) {}},
		{"invalid_ack", func(a *AckResult) { a.SessionID = "stale" }},
		{"invalid_ack", func(a *AckResult) { a.DesktopID = "other" }},
		{"invalid_ack", func(a *AckResult) { a.Results.Bilibili = ItemResult{} }},
		{"invalid_ack", func(a *AckResult) { a.Results.Spatial = ok }},
		{"invalid_ack", func(a *AckResult) { a.OK = false }},
		{"partial", func(a *AckResult) { a.Results.Avm.Verified = false }},
		{"partial", func(a *AckResult) { a.Status = "partial"; a.Results.Bilibili.Saved = false }},
		{"cancelled", func(a *AckResult) { a.Status = "cancelled" }},
		{"rejected", func(a *AckResult) { a.Status = "rejected" }},
	} {
		a := good
		tc.change(&a)
		raw, _ := json.Marshal(a)
		ack := s.validate(raw)
		if ack.Status != tc.status || ack.OK != (tc.status == "applied") {
			t.Fatalf("%s got %s ok=%t", tc.status, ack.Status, ack.OK)
		}
	}
	for _, raw := range []string{"", "bad", "null", "{}", "[]", `{"ok":true}garbage`, `{"ok":true,"status":"partial"}`, `{"ok":true,"session_id":"wrong"}`, `{"ok":true,"protocol_version":2}`, `{"ok":false}`} {
		if a := s.validate([]byte(raw)); a.OK || a.Status != "invalid_ack" {
			t.Errorf("accepted %q", raw)
		}
	}
	if a := s.validate([]byte(`{"ok":true}`)); !a.OK || a.Status != "legacy" {
		t.Error("missing explicit v1 result")
	}
}

func TestBadJSONTimeoutAndClose(t *testing.T) {
	for _, want := range []string{"invalid_ack", "unconfirmed", "cancelled"} {
		t.Run(want, func(t *testing.T) {
			s := testPair(t, 300*time.Millisecond)
			post := func(path, code, body string) int {
				r := httptest.NewRequest("POST", path, strings.NewReader(body))
				r.Header.Set("X-Pair-Token", code)
				w := httptest.NewRecorder()
				s.server.Handler.ServeHTTP(w, r)
				return w.Code
			}
			if post("/ack", s.Code, `{"ok":true}`) != http.StatusConflict || post("/pair", s.Code[:6], "") != 403 || post("/pair", s.Code, "") != 200 {
				t.Fatal("pair sequencing")
			}
			if want == "invalid_ack" && post("/ack", s.Code, "{") != 400 {
				t.Fatal("invalid JSON accepted")
			}
			if want == "cancelled" {
				s.Close()
			}
			got, err := s.Wait(context.Background())
			if err != nil || got.OK || got.Status != want || got.SessionID != s.SessionID {
				t.Fatal(got.Status, err)
			}
		})
	}
}
