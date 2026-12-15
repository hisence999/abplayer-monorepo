package bootstrap

import (
	"context"
	"errors"
	"net/http"
	"slices"
	"strings"
	"testing"
	"time"
)

func TestMirrorOptInAndEnvironmentPriority(t *testing.T) {
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	for _, k := range []string{"UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_PYTHON_INSTALL_MIRROR", "HF_ENDPOINT"} {
		t.Setenv(k, "")
	}
	t.Setenv("HTTPS_PROXY", "http://localhost:4000")
	r := NewRuntimeManager(nil)
	mirrorWheels, mirrorPyPI := WheelMirrors[0].URL(), PyPIMirrors[0].URL()
	input := officialWheels + "torch.whl#sha256=123\n" + officialWheels + "torchvision.whl#sha256=456"
	if r.wheelSource(input) != input || slices.Contains(r.pipEnv(), "UV_DEFAULT_INDEX="+mirrorPyPI) || slices.Contains(r.pipEnv(), "UV_PYTHON_INSTALL_MIRROR="+pythonMirror) || len(r.ModelEnv(nil)) != 0 {
		t.Fatal("mirror enabled by default")
	}
	r.SetDownloadMirror(true, "", "")
	env := r.pipEnv()
	if !slices.Contains(env, "UV_DEFAULT_INDEX="+mirrorPyPI) || !slices.Contains(env, "UV_PYTHON_INSTALL_MIRROR="+pythonMirror) || !slices.Contains(env, "HTTPS_PROXY=http://localhost:4000") ||
		r.wheelSource(input) != strings.ReplaceAll(input, officialWheels, mirrorWheels) {
		t.Fatal("incorrect wheel source or proxy")
	}
	if got := r.wheelSource("https://github.com/owner/repo/releases/latest/download/latest.json"); !strings.HasPrefix(got, "https://github.com/") {
		t.Fatal(got)
	}
	hf := r.ModelEnv(nil)
	if !slices.Contains(hf, "HF_ENDPOINT="+mirrorHF) || !slices.Contains(hf, "HF_HUB_DISABLE_IMPLICIT_TOKEN=1") {
		t.Fatal(hf)
	}
	t.Setenv("HF_ENDPOINT", "https://example.invalid")
	t.Setenv("UV_INDEX_URL", "https://example.invalid/simple")
	t.Setenv("UV_PYTHON_INSTALL_MIRROR", "https://example.invalid/python")
	t.Setenv("UV_CONCURRENT_DOWNLOADS", "2")
	t.Setenv("UV_HTTP_TIMEOUT", "240")
	if slices.Contains(r.pipEnv(), "UV_CONCURRENT_DOWNLOADS=4") || slices.Contains(r.pipEnv(), "UV_HTTP_TIMEOUT=120") {
		t.Fatal("overrode explicit uv limits")
	}
	if len(r.ModelEnv(nil)) != 0 || slices.Contains(r.pipEnv(), "UV_DEFAULT_INDEX="+mirrorPyPI) || slices.Contains(r.pipEnv(), "UV_PYTHON_INSTALL_MIRROR="+pythonMirror) {
		t.Fatal("overrode explicit settings")
	}
	r.SetDownloadMirror(false, "", "")
	if r.wheelSource(input) != input {
		t.Fatal("did not switch back for the next range")
	}
}

func TestMirrorHintOnlyOnSlowOrFailedDownloads(t *testing.T) {
	r := NewRuntimeManager(nil)
	d := r.BeginDownload("spatial")
	if hint, wait := r.MirrorHint(d.last); hint != "" || wait != slowWindow {
		t.Fatal(hint, wait)
	}
	if hint, _ := r.MirrorHint(d.last.Add(slowWindow)); !strings.Contains(hint, "下载较慢") {
		t.Fatal("missing stalled download hint")
	}
	d.Progress(1 << 30)
	d.since = time.Now().Add(-slowWindow)
	d.Progress((1 << 30) + (8 << 20))
	if hint, _ := r.MirrorHint(d.last); hint == "" {
		t.Fatal("8 MiB in 30s should trigger a hint")
	}
	d.since = time.Now().Add(-slowWindow)
	d.Progress((1 << 30) + (64 << 20))
	if hint, _ := r.MirrorHint(d.last); hint != "" {
		t.Fatal("hint persisted after recovery")
	}
	d.Finish(errors.New("failed to download torch.whl#sha256=123: timeout"))
	if hint, _ := r.MirrorHint(time.Now()); !strings.Contains(hint, "下载失败") {
		t.Fatal("no error prompt")
	}
	for _, err := range []error{context.Canceled, errors.New("下载失败: SHA256 校验失败"), errors.New("failed to download: access is denied"), nil} {
		r.BeginDownload("spatial").Finish(err)
		if hint, _ := r.MirrorHint(time.Now()); hint != "" {
			t.Fatalf("unexpected prompt for %v: %s", err, hint)
		}
	}
	r.SetDownloadMirror(true, "", "")
	r.BeginDownload("avm").Finish(errors.New("connection reset"))
	if hint, _ := r.MirrorHint(time.Now()); hint != "" {
		t.Fatal("prompt while enabled")
	}
}

func TestAutoProbeMirrorSelectsFastestReachableMirror(t *testing.T) {
	r := NewRuntimeManager(nil)
	r.SetDownloadMirror(false, "", "")
	var hookOn bool
	var hookWheel, hookPyPI, hookSummary string
	r.SetAutoMirrorHook(func(on bool, wheelHost, indexHost, summary string) {
		hookOn, hookWheel, hookPyPI, hookSummary = on, wheelHost, indexHost, summary
	})
	r.probeURL = func(ctx context.Context, rawURL string, direct bool) (time.Duration, bool) {
		switch {
		case !direct:
			return 0, false // official blocked
		case strings.Contains(rawURL, "mirror.sjtu.edu.cn"):
			return 60 * time.Millisecond, true
		case strings.Contains(rawURL, "mirrors.nju.edu.cn"):
			return 240 * time.Millisecond, true
		case strings.Contains(rawURL, "mirrors.ustc.edu.cn"):
			return 50 * time.Millisecond, true
		case strings.Contains(rawURL, "pypi.tuna.tsinghua.edu.cn"):
			return 180 * time.Millisecond, true
		case strings.Contains(rawURL, "hf-mirror.com"):
			return 80 * time.Millisecond, true
		default:
			return 0, false
		}
	}
	switched, summary := r.AutoProbeMirror(t.Context())
	if !switched || !hookOn || hookWheel != "mirror.sjtu.edu.cn" || hookPyPI != "mirrors.ustc.edu.cn" || summary == "" || hookSummary != summary {
		t.Fatalf("expected fastest reachable mirrors (sjtu/ustc), got switched=%v on=%v wheel=%q pypi=%q summary=%q",
			switched, hookOn, hookWheel, hookPyPI, summary)
	}
	if got := r.wheelSource(officialWheels + "torch.whl"); !strings.HasPrefix(got, "https://mirror.sjtu.edu.cn/") {
		t.Fatalf("wheelSource did not apply probed mirror: %s", got)
	}
	// Manual mirror choice must disable subsequent auto overrides.
	r2 := NewRuntimeManager(nil)
	r2.SetDownloadMirrorManual(false, "", "")
	r2.probeURL = func(ctx context.Context, rawURL string, direct bool) (time.Duration, bool) {
		return 10 * time.Millisecond, direct
	}
	if sw, _ := r2.AutoProbeMirror(t.Context()); sw || r2.mirrorEnabled() {
		t.Fatal("manual mirror preference must not be overridden by auto probe")
	}
	// HF-mirror alone must NOT flip global mirror when all PyTorch/PyPI mirrors failed
	// while official PyTorch/PyPI are healthy.
	r3 := NewRuntimeManager(nil)
	r3.SetDownloadMirror(false, "", "")
	r3.probeURL = func(ctx context.Context, rawURL string, direct bool) (time.Duration, bool) {
		switch {
		case rawURL == officialWheels || rawURL == officialPyPI:
			return 120 * time.Millisecond, true
		case rawURL == mirrorHF+"/":
			return 60 * time.Millisecond, true
		default:
			return 0, false
		}
	}
	if sw, _ := r3.AutoProbeMirror(t.Context()); sw || r3.mirrorEnabled() {
		t.Fatal("HF-mirror alone should not enable global mirror when package mirrors are unreachable")
	}
}

func TestWheelProxyBypassesSJTUS3Redirect(t *testing.T) {
	t.Setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
	t.Setenv("NO_PROXY", "")
	for _, raw := range []string{
		"https://mirrors.nju.edu.cn/pytorch/whl/cu128/torch.whl",
		"https://mirror.sjtu.edu.cn/pytorch-wheels/cu128/torch.whl",
		"https://s3.jcloud.sjtu.edu.cn/bucket/pytorch-wheels/cu128/torch.whl",
		"https://mirrors.sjtug.sjtu.edu.cn/pytorch-wheels/cu128/torch.whl",
	} {
		req, err := http.NewRequest(http.MethodGet, raw, nil)
		if err != nil {
			t.Fatal(err)
		}
		got, err := wheelProxy(req)
		if err != nil || got != nil {
			t.Fatalf("expected direct connection for %s, got proxy=%v err=%v", raw, got, err)
		}
	}
	r := NewRuntimeManager(nil)
	r.SetDownloadMirror(true, "mirror.sjtu.edu.cn", "")
	foundNoProxy := false
	for _, entry := range r.pipEnv() {
		if strings.HasPrefix(entry, "NO_PROXY=") && strings.Contains(entry, sjtuS3Host) {
			foundNoProxy = true
			break
		}
	}
	if !foundNoProxy {
		t.Fatalf("expected %s in NO_PROXY", sjtuS3Host)
	}
}
