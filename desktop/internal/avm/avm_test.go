package avm

import (
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

func TestAuditCleanReleaseDir(t *testing.T) {
	cleanDir := t.TempDir()
	if err := os.WriteFile(filepath.Join(cleanDir, "AVM-1.13.1.exe"), []byte("MZ"), 0o644); err != nil {
		t.Fatal(err)
	}
	ok, msg := AuditCleanReleaseDir(cleanDir)
	if !ok {
		t.Fatalf("expected clean release to pass audit, got: %s", msg)
	}

	// Inject private runtime data and confirm audit catches it.
	if err := os.MkdirAll(filepath.Join(cleanDir, "data"), 0o755); err != nil {
		t.Fatal(err)
	}
	ok, _ = AuditCleanReleaseDir(cleanDir)
	if ok {
		t.Fatal("expected audit to reject directory containing data/")
	}
}

func TestMovieCountDistinguishesEmptyLibraryFromFailure(t *testing.T) {
	for _, tc := range []struct {
		body  string
		count int
		ok    bool
	}{
		{`{"movies":2410}`, 2410, true}, {`{"movies":0}`, 0, true},
		{`{"movies":-1}`, 0, false}, {`{}`, 0, false}, {`not JSON`, 0, false},
	} {
		srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path != "/api/stats" {
				t.Errorf("wrong endpoint %s", r.URL.Path)
			}
			fmt.Fprint(w, tc.body)
		}))
		m := NewManager("", srv.Listener.Addr().(*net.TCPAddr).Port, nil, nil)
		count, err := m.MovieCount(t.Context())
		srv.Close()
		if count != tc.count || (err == nil) != tc.ok {
			t.Fatalf("%s: count=%d err=%v", tc.body, count, err)
		}
	}
}

func TestCleanFrontendBootstrapsWithNpmCI(t *testing.T) {
	if _, err := exec.LookPath("npm"); err != nil {
		t.Skip("requires npm")
	}
	root := t.TempDir()
	t.Setenv("npm_config_offline", "true")
	t.Setenv("npm_config_cache", t.TempDir())
	t.Setenv("npm_config_audit", "false")
	t.Setenv("npm_config_update_notifier", "false")
	for file, text := range map[string]string{
		"package.json":      `{"name":"offline-test","version":"1.0.0","scripts":{"postinstall":"node prep.js","build":"node build.js"}}`,
		"package-lock.json": `{"name":"offline-test","version":"1.0.0","lockfileVersion":3,"requires":true,"packages":{"":{"name":"offline-test","version":"1.0.0"}}}`,
		"prep.js":           `const fs=require('fs');fs.mkdirSync('node_modules',{recursive:true});fs.appendFileSync('calls','ci ')`,
		"build.js":          `require('fs').appendFileSync('calls','build ')`,
	} {
		if err := os.WriteFile(filepath.Join(root, file), []byte(text), 0600); err != nil {
			t.Fatal(err)
		}
	}
	m := NewManager("", 18770, nil, nil)
	for range 2 {
		if err := m.buildFrontend(t.Context(), root); err != nil {
			t.Fatalf("build: %v, %v", err, m.PackLogs())
		}
	}
	if got, err := os.ReadFile(filepath.Join(root, "calls")); err != nil || string(got) != "ci build build " {
		t.Fatalf("first install should run ci exactly once, got %q %v", got, err)
	}
}

func TestSanitizeLogLineRedactsTokens(t *testing.T) {
	got := sanitizeLogLine("远程访问令牌: secret-example-value")
	if got != "[redacted token line]" {
		t.Fatalf("expected token line redacted, got %q", got)
	}
	if plain := sanitizeLogLine("INFO: Uvicorn running on 0.0.0.0:8770"); plain != "INFO: Uvicorn running on 0.0.0.0:8770" {
		t.Fatalf("unexpected modification of normal log: %q", plain)
	}
}
