package apk

import (
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The release gate runs the same verifier as the downloaded-APK path, in
// addition to Android's apksigner. Fixture tests below do not need a keystore.
func TestSignedReleaseAPK(t *testing.T) {
	path := os.Getenv("ABPLAYER_TEST_SIGNED_APK")
	if path == "" {
		t.Skip("signed APK supplied only during release")
	}
	pin := NewUpdater().certPin
	got, err := verifiedSigner(path)
	if err != nil || !validDigest(pin) || !strings.EqualFold(got, pin) {
		t.Fatalf("desktop verifier rejected release: signer=%q err=%v", got, err)
	}
}

func TestLatestDownloads(t *testing.T) {
	payload := []byte("test bytes")
	pin := strings.Repeat("1", 64)
	for _, tc := range []string{"new", "current", "older", "hash", "certificate", "network", "signature", "traversal", "missing-pin"} {
		t.Run(tc, func(t *testing.T) {
			const prefix = "/qy4747/abplayer-monorepo/releases/latest/download/"
			a := ReleaseAsset{Version: "1.0+8", VersionCode: 8, Name: "ABPlayer-Release.apk", SHA256: fmt.Sprintf("%x", sha256.Sum256(payload))}
			if tc == "hash" {
				a.SHA256 = strings.Repeat("2", 64)
			}
			if tc == "traversal" {
				a.Name = "../other.apk"
			}
			s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				switch r.URL.Path {
				case prefix + "latest.json", prefix + a.Name:
					http.Redirect(w, r, "/assets/"+filepath.Base(r.URL.Path), 302)
				case "/assets/latest.json":
					json.NewEncoder(w).Encode(map[string]any{"apk": a})
				case "/assets/" + a.Name:
					w.Write(payload)
				default:
					http.NotFound(w, r)
				}
			}))
			defer s.Close()
			u := NewUpdater()
			u.origin = s.URL
			u.certPin = pin
			if tc == "missing-pin" {
				u.certPin = ""
			}
			if tc == "network" {
				s.Close()
			}
			if tc != "signature" {
				u.signer = func(path string) (string, error) {
					if tc == "hash" {
						t.Fatal("signature check before SHA256")
					}
					if tc == "certificate" {
						return strings.Repeat("0", 64), nil
					}
					return pin, nil
				}
			}
			rel, err := u.FetchLatest(t.Context(), "")
			if tc == "network" || tc == "traversal" {
				if err == nil {
					t.Fatal("invalid manifest accepted")
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			if tc == "current" || tc == "older" {
				if rel.NewerThan(8) || rel.NewerThan(9) {
					t.Fatal("unexpected update")
				}
				return
			}
			if !rel.NewerThan(7) {
				t.Fatal("missing update")
			}
			dir := t.TempDir()
			path, err := u.DownloadReleaseAPK(t.Context(), rel, dir, nil)
			if tc == "new" {
				got, e := os.ReadFile(path)
				if err != nil || e != nil || string(got) != string(payload) {
					t.Fatal(err, e)
				}
			} else {
				files, _ := os.ReadDir(dir)
				if err == nil || len(files) != 0 {
					t.Fatal(err, files)
				}
			}
		})
	}
}

func TestSignedAPK(t *testing.T) {
	path := os.Getenv("ABPLAYER_SIGNED_TEST_APK")
	if path == "" {
		t.Skip("optional local signed APK")
	}
	got, err := verifiedSigner(path)
	if err != nil || !validDigest(got) {
		t.Fatal(err)
	}
	if want := os.Getenv("ABPLAYER_TEST_CERT_SHA256"); want != "" && !strings.EqualFold(got, want) {
		t.Fatal("signer mismatch")
	}
}

func TestDiscoverLocalAPK(t *testing.T) {
	dir := t.TempDir()
	buildDir := filepath.Join(dir, "Build")
	if err := os.MkdirAll(buildDir, 0o755); err != nil {
		t.Fatal(err)
	}
	apkFile := filepath.Join(buildDir, "ABPlayer.apk")
	if err := os.WriteFile(apkFile, []byte("PK\x03\x04"), 0o644); err != nil {
		t.Fatal(err)
	}
	found := DiscoverLocalAPK(dir, "")
	if found == nil || found.Name != "ABPlayer.apk" || found.Size != 4 || found.Adjacent {
		t.Fatalf("unexpected local APK discovery: %+v", found)
	}

	exeDir := t.TempDir()
	sib := filepath.Join(exeDir, "ABPlayer-Release.apk")
	if err := os.WriteFile(sib, []byte("PK\x03\x04release"), 0o644); err != nil {
		t.Fatal(err)
	}
	oldPicked := filepath.Join(t.TempDir(), "old.apk")
	if err := os.WriteFile(oldPicked, []byte("PK\x03\x04old"), 0o644); err != nil {
		t.Fatal(err)
	}
	foundSib := discoverLocalAPKIn(exeDir, dir, oldPicked)
	if foundSib == nil || foundSib.Path != sib || foundSib.Name != "ABPlayer-Release.apk" || !foundSib.Adjacent {
		t.Fatalf("expected sibling release APK to take priority: %+v", foundSib)
	}
}

func TestLatestDesktopEntry(t *testing.T) {
	const prefix = "/qy4747/abplayer-monorepo/releases/latest/download/"
	apkAsset := ReleaseAsset{Version: "1.2.1+6", VersionCode: 6, Name: "ABPlayer-Release.apk", SHA256: strings.Repeat("a", 64)}
	for _, tc := range []struct {
		name      string
		avm       *ReleaseAsset
		wantErr   bool
		wantNewer bool
	}{
		{"newer", &ReleaseAsset{Version: "1.13.3", VersionCode: 1013003, Name: "ABPlayer-Desktop.exe", SHA256: strings.Repeat("b", 64)}, false, true},
		{"current", &ReleaseAsset{Version: "1.13.2", VersionCode: 1013002, Name: "ABPlayer-Desktop.exe", SHA256: strings.Repeat("b", 64)}, false, false},
		{"traversal", &ReleaseAsset{Version: "1.13.3", VersionCode: 1013003, Name: "../ABPlayer-Desktop.exe", SHA256: strings.Repeat("b", 64)}, true, false},
		{"bad-hash", &ReleaseAsset{Version: "1.13.3", VersionCode: 1013003, Name: "ABPlayer-Desktop.exe", SHA256: "not-a-hash"}, true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path != prefix+"latest.json" {
					http.NotFound(w, r)
					return
				}
				json.NewEncoder(w).Encode(map[string]any{"apk": apkAsset, "avm": tc.avm})
			}))
			defer s.Close()
			u := NewUpdater()
			u.origin = s.URL
			rel, err := u.FetchLatest(t.Context(), "")
			if tc.wantErr {
				if err == nil {
					t.Fatal("invalid desktop manifest accepted")
				}
				return
			}
			if err != nil {
				t.Fatal(err)
			}
			if rel.DesktopAsset == nil {
				t.Fatal("missing desktop asset")
			}
			if got := rel.DesktopNewerThan(1013002); got != tc.wantNewer {
				t.Fatalf("DesktopNewerThan=%v want %v", got, tc.wantNewer)
			}
			if rel.DesktopNewerThan(0) {
				t.Fatal("unknown local version should not trigger desktop update")
			}
		})
	}
}
