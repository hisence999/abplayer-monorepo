//go:build windows && embed_bundle && proxy_smoke

package bootstrap

import (
	"context"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/embedded"
	"ab-player-desktop/internal/sysproxy"
)

// Opt-in only: go test -tags "embed_bundle proxy_smoke" -run TestSystemProxyFirstInstall
// Uses real GitHub, python-build-standalone, PyPI and PyTorch, never a user installation.
func TestSystemProxyFirstInstall(t *testing.T) {
	root := os.Getenv("ABPLAYER_DATA_DIR")
	if !filepath.IsAbs(root) || filepath.Clean(root) != filepath.Clean(config.AppDataDir()) || !strings.HasPrefix(filepath.Base(root), "proxy-smoke-") {
		t.Fatal("set ABPLAYER_DATA_DIR to a new absolute proxy-smoke-* directory")
	}
	if err := os.Mkdir(root, 0700); err != nil && !(os.IsExist(err) && os.Getenv("ABPLAYER_RESUME_SMOKE") == "1") {
		t.Fatal(err)
	}
	for _, key := range []string{"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_EXTRA_INDEX_URL", "UV_PYTHON_INSTALL_MIRROR", "PIP_INDEX_URL"} {
		if err := os.Unsetenv(key); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("UV_PYTHON_PREFERENCE", "only-managed")
	if err := sysproxy.Apply(); err != nil {
		t.Fatal(err)
	}
	req, _ := http.NewRequest("GET", "https://github.com", nil)
	u, err := http.ProxyFromEnvironment(req)
	if err != nil || u == nil || os.Getenv("HTTP_PROXY") == "" || os.Getenv("HTTPS_PROXY") == "" {
		t.Fatal("system proxy unavailable")
	}
	t.Log("Internet Settings selected", u.Host)
	if err := InstallMediaTools(); err != nil {
		t.Fatal(err)
	}
	var r *RuntimeManager
	last := 0
	r = NewRuntimeManager(func() {
		status := r.Status()
		if strings.Contains(status.Stage, "PyTorch") && int(status.Fraction*100) > last {
			last = int(status.Fraction * 100)
			t.Log(status.Stage)
		}
	})
	r.SetDownloadMirror(os.Getenv("ABPLAYER_SMOKE_MIRROR") == "1", "", "")
	t.Log("download mirror", r.mirrorEnabled())
	for _, svc := range []struct {
		name string
		data []byte
	}{{"avm", embedded.AvmZip}, {"spatial", embedded.SpatialZip}} {
		dir := filepath.Join(root, "services", svc.name)
		if _, err := embedded.ExtractService(svc.data, dir); err != nil {
			t.Fatal(err)
		}
		t.Log("provisioning", svc.name)
		exe, err := r.EnsureServiceVenv(context.Background(), dir, svc.name)
		if err != nil {
			t.Fatal(err)
		}
		t.Log("import probe OK", exe)
	}
}
