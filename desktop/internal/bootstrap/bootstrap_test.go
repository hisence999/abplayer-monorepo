package bootstrap

import (
	"archive/zip"
	"bytes"
	"context"
	"crypto/sha256"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/embedded"
)

func TestServiceEnvPreservesProxy(t *testing.T) {
	t.Setenv("HTTP_PROXY", "http://proxy.test:1234")
	t.Setenv("HTTPS_PROXY", "http://secure.test:5678")
	for _, stage := range []bool{false, true} {
		env := ServiceEnv(stage)
		if !slices.Contains(env, "HTTP_PROXY=http://proxy.test:1234") || !slices.Contains(env, "HTTPS_PROXY=http://secure.test:5678") {
			t.Fatal("service lost proxy environment")
		}
	}
}

func TestPicoServiceIsolation(t *testing.T) {
	old := config.DefaultOutputProfile
	t.Cleanup(func() { config.DefaultOutputProfile = old })
	config.DefaultOutputProfile = "pico_space_pro"
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	for _, key := range []string{"AVM_DB_PATH", "SPATIAL_CACHE_DIR", "ABPLAYER_PICO_TEST", "BILI_COOKIE", "NUNIF_HOME", "PYTHONPATH"} {
		t.Setenv(key, "foreign-install")
	}
	env := ServiceEnv(false, "AVM_PORT=18770")
	if !slices.Contains(env, "ABPLAYER_PICO_TEST=1") || !slices.Contains(env, "AVM_PORT=18770") ||
		!slices.Contains(env, "ABPLAYER_DATA_DIR="+config.AppDataDir()) || strings.Contains(strings.Join(env, ";"), "foreign-install") {
		t.Fatal("PICO services inherited another installation")
	}
}

func TestExtractSingleFileFromZip(t *testing.T) {
	dir := t.TempDir()
	zp := filepath.Join(dir, "sample.zip")
	f, err := os.Create(zp)
	if err != nil {
		t.Fatal(err)
	}
	zw := zip.NewWriter(f)
	w, err := zw.Create("nested/uv.exe")
	if err != nil {
		t.Fatal(err)
	}
	_, _ = w.Write([]byte("MZ-UV-MOCK"))
	_ = zw.Close()
	_ = f.Close()

	dst := filepath.Join(dir, "uv.exe")
	if err := extractSingleFileFromZip(zp, "uv.exe", dst); err != nil {
		t.Fatalf("extract failed: %v", err)
	}
	got, err := os.ReadFile(dst)
	if err != nil || string(got) != "MZ-UV-MOCK" {
		t.Fatalf("unexpected extracted content: %q, err=%v", string(got), err)
	}
}

func TestDigestRejectsCorruption(t *testing.T) {
	f := filepath.Join(t.TempDir(), "uv.exe")
	if err := os.WriteFile(f, []byte("abc"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := checkDigest(f, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"); err != nil {
		t.Fatal(err)
	}
	if checkDigest(f, "00") == nil {
		t.Fatal("bad SHA256 accepted")
	}
}

func TestRequirementsStamp(t *testing.T) {
	dir := t.TempDir()
	req := filepath.Join(dir, "requirements.txt")
	_ = os.WriteFile(req, []byte("fastapi>=0.115\nuvicorn\n"), 0o644)
	s1 := requirementsStamp(req)
	if len(s1) != 64 {
		t.Fatalf("expected non-empty stamp, got %q", s1)
	}
	_ = writeStamp(dir, s1)
	if readStamp(dir) != s1 {
		t.Fatalf("stamp read mismatch")
	}
	if err := os.WriteFile(req, []byte("fastapi>=0.116\nuvicorn\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if requirementsStamp(req) == s1 {
		t.Fatal("requirements change did not invalidate stamp")
	}
}

func TestPythonAndStampAreInsufficient(t *testing.T) {
	dir := t.TempDir()
	t.Setenv("ABPLAYER_DATA_DIR", dir)
	r := NewRuntimeManager(nil)
	ctx, cancel := context.WithCancel(t.Context())
	cancel() // prevent any installer or network access after validation
	for _, name := range []string{"spatial", "avm"} {
		venv := config.VenvDir(name)
		py := filepath.Join(venv, "Scripts", "python.exe")
		if err := os.MkdirAll(filepath.Dir(py), 0700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(py, []byte("broken"), 0600); err != nil {
			t.Fatal(err)
		}
		req := filepath.Join(venv, "requirements.txt")
		if _, err := r.EnsureServiceVenv(ctx, venv, name); err == nil || errors.Is(err, context.Canceled) {
			t.Fatal("missing manifest was accepted", err)
		}
		if err := os.WriteFile(req, []byte("fastapi\n"), 0600); err != nil {
			t.Fatal(err)
		}
		if err := writeStamp(venv, requirementsStamp(req)); err != nil {
			t.Fatal(err)
		}
		if _, err := r.EnsureServiceVenv(ctx, venv, name); !errors.Is(err, context.Canceled) {
			t.Fatal("broken import probe accepted a stale runtime", err)
		}
		if status := r.ServiceStatus(name); status.Active || status.Error == "" {
			t.Fatal(status)
		}
	}
}

func TestSharedWheelsDirAndFindLinksWithRequirementsRewrite(t *testing.T) {
	if runtime.GOOS != "windows" || runtime.GOARCH != "amd64" {
		t.Skip("Windows x64 wheel")
	}
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	r := NewRuntimeManager(nil)
	wheelsDir := AvmWheelsDir()
	if embedded.HasAvmWheels() {
		if got := r.sharedWheelsDir(); got != wheelsDir {
			t.Fatalf("embedded wheelhouse should extract to %q, got %q", wheelsDir, got)
		}
	} else {
		if got := r.sharedWheelsDir(); got != "" {
			t.Fatalf("empty wheel dir should not be returned: %q", got)
		}
		if err := os.MkdirAll(wheelsDir, 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(filepath.Join(wheelsDir, "pillow-13.0.0-cp311-cp311-win_amd64.whl"), []byte("whl"), 0o600); err != nil {
			t.Fatal(err)
		}
		if got := r.sharedWheelsDir(); got != wheelsDir {
			t.Fatalf("expected %q, got %q", wheelsDir, got)
		}
	}

	// Verify uvPipInstall keeps --find-links AND still rewrites -r <req> to -r - with stdin.
	root := filepath.Join("..", "..", "..", "services", "spatial", "requirements.txt")
	data, err := os.ReadFile(root)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(data), "pytest") {
		t.Fatal("production services/spatial/requirements.txt must not include pytest")
	}
	if !strings.Contains(string(data), "httpx") {
		t.Fatal("production services/spatial/requirements.txt must retain runtime httpx")
	}
	row := cudaWheel.FindStringSubmatch(string(data))
	if len(row) != 3 {
		t.Fatal("missing pinned CUDA wheel")
	}
	pin := fmt.Sprintf("%x", sha256.Sum256([]byte("cache")))
	cacheDir := filepath.Join(RuntimeRoot(), "cache", "pinned", pin)
	if err := os.MkdirAll(cacheDir, 0o700); err != nil {
		t.Fatal(err)
	}
	name := strings.ReplaceAll(filepath.Base(row[1]), "%2B", "+")
	if err := os.WriteFile(filepath.Join(cacheDir, name), []byte("cache"), 0o600); err != nil {
		t.Fatal(err)
	}
	req := filepath.Join(cacheDir, "requirements.txt")
	if err := os.WriteFile(req, bytes.Replace(data, []byte(row[2]), []byte(pin), 1), 0o600); err != nil {
		t.Fatal(err)
	}

	var gotArgs []string
	var gotStdin string
	r.runCmd = func(_ context.Context, cmd *exec.Cmd, _ func(string)) (string, error) {
		gotArgs = slices.Clone(cmd.Args)
		if cmd.Stdin != nil {
			b, _ := io.ReadAll(cmd.Stdin)
			gotStdin = string(b)
		}
		return "Installed", nil
	}
	if err := r.uvPipInstall(t.Context(), "uv.exe", cacheDir, "python.exe", "--find-links", wheelsDir, "-r", req); err != nil {
		t.Fatal(err)
	}
	if !slices.Contains(gotArgs, "--find-links") || !slices.Contains(gotArgs, wheelsDir) || !slices.Contains(gotArgs, "-") {
		t.Fatalf("expected --find-links %q and -r -, got args=%v", wheelsDir, gotArgs)
	}
	if !strings.Contains(gotStdin, "torch @ file:///") {
		t.Fatalf("expected stdin local torch rewrite, got %q", gotStdin)
	}
}

func TestUvPipInstallRestartsOnMirrorSwitch(t *testing.T) {
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	for _, k := range []string{"UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_PYTHON_INSTALL_MIRROR"} {
		t.Setenv(k, "")
	}
	r := NewRuntimeManager(nil)
	r.SetDownloadMirror(true, "mirrors.nju.edu.cn", "pypi.tuna.tsinghua.edu.cn")

	var attempts atomic.Int32
	var seenEnvs [][]string
	firstStarted := make(chan struct{})
	r.runCmd = func(cmdCtx context.Context, cmd *exec.Cmd, _ func(string)) (string, error) {
		n := attempts.Add(1)
		seenEnvs = append(seenEnvs, slices.Clone(cmd.Env))
		if n == 1 {
			close(firstStarted)
			<-cmdCtx.Done()
			return "stalled on old mirror", cmdCtx.Err()
		}
		return "Installed", nil
	}

	errCh := make(chan error, 1)
	go func() {
		errCh <- r.uvPipInstall(t.Context(), "uv.exe", t.TempDir(), "python.exe", "--upgrade", "--no-deps", "yt-dlp")
	}()
	<-firstStarted
	// Identical mirror setting must NOT interrupt the active uv process.
	r.SetDownloadMirrorManual(true, "mirrors.nju.edu.cn", "pypi.tuna.tsinghua.edu.cn")
	select {
	case err := <-errCh:
		t.Fatalf("unchanged mirror should not have interrupted uv: %v", err)
	case <-time.After(60 * time.Millisecond):
	}
	// Switching to a different PyPI mirror must cancel and restart uv with the new index.
	r.SetDownloadMirrorManual(true, "mirrors.nju.edu.cn", "mirrors.ustc.edu.cn")
	if err := <-errCh; err != nil {
		t.Fatalf("expected restart to succeed on new mirror, got: %v", err)
	}
	if attempts.Load() != 2 {
		t.Fatalf("expected 2 uv attempts, got %d", attempts.Load())
	}
	if !slices.Contains(seenEnvs[0], "UV_DEFAULT_INDEX="+PyPIMirrors.Selected("pypi.tuna.tsinghua.edu.cn").URL()) {
		t.Fatalf("attempt 1 missing initial mirror env: %v", seenEnvs[0])
	}
	if !slices.Contains(seenEnvs[1], "UV_DEFAULT_INDEX="+PyPIMirrors.Selected("mirrors.ustc.edu.cn").URL()) {
		t.Fatalf("attempt 2 missing switched mirror env: %v", seenEnvs[1])
	}
}

func TestUvPipInstallStopsOnParentCancel(t *testing.T) {
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	r := NewRuntimeManager(nil)
	ctx, cancel := context.WithCancel(t.Context())
	var attempts atomic.Int32
	started := make(chan struct{})
	r.runCmd = func(cmdCtx context.Context, _ *exec.Cmd, _ func(string)) (string, error) {
		attempts.Add(1)
		close(started)
		<-cmdCtx.Done()
		return "", cmdCtx.Err()
	}
	errCh := make(chan error, 1)
	go func() {
		errCh <- r.uvPipInstall(ctx, "uv.exe", t.TempDir(), "python.exe", "yt-dlp")
	}()
	<-started
	cancel()
	if err := <-errCh; !errors.Is(err, context.Canceled) {
		t.Fatalf("expected context.Canceled, got %v", err)
	}
	if attempts.Load() != 1 {
		t.Fatalf("parent cancel must not retry, got %d attempts", attempts.Load())
	}
}

func TestUpgradeYtDlpGuards(t *testing.T) {
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	r := NewRuntimeManager(nil)
	if _, _, err := r.UpgradeYtDlp(t.Context(), t.TempDir()); err == nil || !strings.Contains(err.Error(), "尚未准备") {
		t.Fatalf("expected missing spatial venv error, got %v", err)
	}
	// Fake spatial python so we can verify spatial provisioning exclusion guard.
	py := filepath.Join(config.VenvDir("spatial"), "Scripts", "python.exe")
	if err := os.MkdirAll(filepath.Dir(py), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(py, []byte("stub"), 0o600); err != nil {
		t.Fatal(err)
	}
	r.mu.Lock()
	r.services["spatial"] = Progress{Active: true, Service: "spatial"}
	r.mu.Unlock()
	if _, _, err := r.UpgradeYtDlp(t.Context(), t.TempDir()); err == nil || !strings.Contains(err.Error(), "正在配置中") {
		t.Fatalf("expected busy guard error, got %v", err)
	}
}
