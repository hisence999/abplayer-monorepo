package bootstrap

import (
	"context"
	"errors"
	"net/http"
	"net/url"
	"os"
	"strings"
	"sync"
	"time"
)

const (
	desktopUserAgent = "ABPlayer-Desktop/1.2"
	officialWheels   = "https://download-r2.pytorch.org/whl/cu128/"
	officialPyPI     = "https://pypi.org/simple/"
	officialHF       = "https://huggingface.co/"
	sjtuAlias        = "mirrors.sjtug.sjtu.edu.cn"
	sjtuS3Host       = "s3.jcloud.sjtu.edu.cn"
	hfHost           = "hf-mirror.com"
	mirrorHF         = "https://" + hfHost
	pythonMirrorHost = "registry.npmmirror.com"
	pythonMirror     = "https://" + pythonMirrorHost + "/-/binary/python-build-standalone"
	slowWindow       = 30 * time.Second
	mirrorProbeLimit = 2500 * time.Millisecond
)

// Settings store only a site identifier. The address and direct-routing
// exceptions are derived from the same list of supported hosts.
type MirrorSite struct {
	Label, Host, path string
}

type MirrorSites []MirrorSite

var WheelMirrors = MirrorSites{
	{"南京大学", "mirrors.nju.edu.cn", "/pytorch/whl/cu128/"},
	{"上海交大", "mirror.sjtu.edu.cn", "/pytorch-wheels/cu128/"},
	{"阿里云", "mirrors.aliyun.com", "/pytorch-wheels/cu128/"},
}

var PyPIMirrors = MirrorSites{
	{"清华大学", "pypi.tuna.tsinghua.edu.cn", "/simple"},
	{"中科大", "mirrors.ustc.edu.cn", "/pypi/simple"},
	{"阿里云", "mirrors.aliyun.com", "/pypi/simple"},
	{"腾讯云", "mirrors.cloud.tencent.com", "/pypi/simple"},
	{"华为云", "repo.huaweicloud.com", "/repository/pypi/simple"},
}

func (sites MirrorSites) Selected(host string) MirrorSite {
	for _, site := range sites {
		if site.Host == host {
			return site
		}
	}
	return sites[0]
}

func (site MirrorSite) URL() string { return "https://" + site.Host + site.path }

func (r *RuntimeManager) SetDownloadMirror(on bool, wheel, index string) {
	r.setDownloadMirror(on, wheel, index, false)
}

func (r *RuntimeManager) SetDownloadMirrorManual(on bool, wheel, index string) {
	r.setDownloadMirror(on, wheel, index, true)
}

func (r *RuntimeManager) SetAutoMirrorHook(fn func(on bool, wheelHost, indexHost, summary string)) {
	r.mu.Lock()
	r.onAutoMirror = fn
	r.mu.Unlock()
}

func (r *RuntimeManager) IsMirrorManual() bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.mirrorManual
}

func (r *RuntimeManager) mirrorNotifyLocked() {
	if r.mirrorChanged != nil {
		close(r.mirrorChanged)
	}
	r.mirrorChanged = make(chan struct{})
}

func (r *RuntimeManager) mirrorWatch() <-chan struct{} {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.mirrorChanged == nil {
		r.mirrorChanged = make(chan struct{})
	}
	return r.mirrorChanged
}

func (r *RuntimeManager) setDownloadMirror(on bool, wheel, index string, manual bool) {
	r.mu.Lock()
	defer r.mu.Unlock()
	wSite := WheelMirrors.Selected(wheel)
	pSite := PyPIMirrors.Selected(index)
	changed := r.mirror != on || (on && (r.wheelHost != wSite.Host || r.indexHost != pSite.Host))
	r.mirror = on
	r.wheelHost = wSite.Host
	r.indexHost = pSite.Host
	r.wheelURL = wSite.URL()
	r.indexURL = pSite.URL()
	if manual {
		r.mirrorManual = true
		r.autoProbed = true
	}
	if on {
		for k, d := range r.transfers {
			if d.failed {
				delete(r.transfers, k)
			}
		}
	}
	if changed {
		r.mirrorNotifyLocked()
	}
}

func defaultProbeURL(ctx context.Context, rawURL string, direct bool) (time.Duration, bool) {
	req, err := http.NewRequestWithContext(ctx, http.MethodHead, rawURL, nil)
	if err != nil {
		return 0, false
	}
	req.Header.Set("User-Agent", desktopUserAgent)
	tr := &http.Transport{
		DisableKeepAlives:     true,
		TLSHandshakeTimeout:   2 * time.Second,
		ResponseHeaderTimeout: 2 * time.Second,
	}
	if !direct {
		tr.Proxy = http.ProxyFromEnvironment
	}
	defer tr.CloseIdleConnections()
	client := &http.Client{
		Transport:     tr,
		Timeout:       mirrorProbeLimit,
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
	start := time.Now()
	resp, err := client.Do(req)
	if err != nil {
		return 0, false
	}
	_ = resp.Body.Close()
	if resp.StatusCode < 200 || resp.StatusCode >= 400 {
		return 0, false
	}
	return time.Since(start), true
}

type probeOutcome struct {
	site MirrorSite
	rtt  time.Duration
	ok   bool
}

func probeFastestSite(ctx context.Context, probe func(context.Context, string, bool) (time.Duration, bool), sites MirrorSites) (MirrorSite, time.Duration, bool) {
	results := make([]probeOutcome, len(sites))
	var wg sync.WaitGroup
	for i, s := range sites {
		wg.Add(1)
		go func(idx int, site MirrorSite) {
			defer wg.Done()
			rtt, ok := probe(ctx, site.URL(), true)
			results[idx] = probeOutcome{site: site, rtt: rtt, ok: ok}
		}(i, s)
	}
	wg.Wait()
	var best MirrorSite
	var bestRTT time.Duration
	found := false
	for _, res := range results {
		if !res.ok {
			continue
		}
		if !found || res.rtt < bestRTT {
			best, bestRTT, found = res.site, res.rtt, true
		}
	}
	return best, bestRTT, found
}

// AutoProbeMirror runs a single fast parallel HEAD probe before cloud installs/downloads
// to pick the fastest reachable mirror or direct source unless the user locked settings manually.
func (r *RuntimeManager) AutoProbeMirror(ctx context.Context) (switched bool, summary string) {
	if r == nil || ctx.Err() != nil {
		return false, ""
	}
	r.probeMu.Lock()
	defer r.probeMu.Unlock()

	r.mu.Lock()
	if r.autoProbed || r.mirrorManual {
		r.mu.Unlock()
		return false, ""
	}
	probe := r.probeURL
	hook := r.onAutoMirror
	r.mu.Unlock()

	if probe == nil {
		probe = defaultProbeURL
	}
	pctx, cancel := context.WithTimeout(ctx, mirrorProbeLimit)
	defer cancel()

	var (
		wg                     sync.WaitGroup
		offWheelRTT, offPyRTT  time.Duration
		offWheelOK, offPyOK    bool
		bestWheel, bestPyPI    MirrorSite
		bestWheelRTT, bestPyRT time.Duration
		bestWheelOK, bestPyOK  bool
		hfMirrorOK             bool
		offHFOK                bool
	)
	wg.Add(6)
	go func() { defer wg.Done(); offWheelRTT, offWheelOK = probe(pctx, officialWheels, false) }()
	go func() { defer wg.Done(); offPyRTT, offPyOK = probe(pctx, officialPyPI, false) }()
	go func() { defer wg.Done(); _, offHFOK = probe(pctx, officialHF, false) }()
	go func() { defer wg.Done(); bestWheel, bestWheelRTT, bestWheelOK = probeFastestSite(pctx, probe, WheelMirrors) }()
	go func() { defer wg.Done(); bestPyPI, bestPyRT, bestPyOK = probeFastestSite(pctx, probe, PyPIMirrors) }()
	go func() { defer wg.Done(); _, hfMirrorOK = probe(pctx, mirrorHF+"/", true) }()
	wg.Wait()
	if ctx.Err() != nil {
		return false, ""
	}

	officialOK := offWheelOK && offPyOK
	pkgMirrorOK := bestWheelOK || bestPyOK
	mirrorOK := pkgMirrorOK || hfMirrorOK

	var (
		wantMirror bool
		wantWheel  MirrorSite
		wantPyPI   MirrorSite
		changed    bool
	)
	r.mu.Lock()
	if r.autoProbed || r.mirrorManual {
		r.mu.Unlock()
		return false, ""
	}
	curMirror, curWheel, curIndex := r.mirror, r.wheelHost, r.indexHost
	wantMirror = curMirror
	wantWheel = WheelMirrors.Selected(curWheel)
	wantPyPI = PyPIMirrors.Selected(curIndex)
	if bestWheelOK {
		wantWheel = bestWheel
	}
	if bestPyOK {
		wantPyPI = bestPyPI
	}
	if !curMirror {
		officialSlow := officialOK && (offWheelRTT > 1200*time.Millisecond || offPyRTT > 1200*time.Millisecond)
		mirrorMuchFaster := bestWheelOK && bestPyOK &&
			bestWheelRTT*2 < offWheelRTT && bestPyRT*2 < offPyRTT
		if (!officialOK && mirrorOK) ||
			(pkgMirrorOK && !offHFOK && hfMirrorOK) ||
			(officialSlow && mirrorMuchFaster) {
			wantMirror = true
		}
	} else if !mirrorOK && officialOK {
		wantMirror = false
	}
	changed = wantMirror != curMirror || (wantMirror && (wantWheel.Host != curWheel || wantPyPI.Host != curIndex))
	r.autoProbed = true
	if changed {
		r.mirror = wantMirror
		r.wheelHost = wantWheel.Host
		r.indexHost = wantPyPI.Host
		r.wheelURL = wantWheel.URL()
		r.indexURL = wantPyPI.URL()
		r.mirrorNotifyLocked()
	}
	r.mu.Unlock()

	if !changed {
		return false, ""
	}
	if wantMirror {
		summary = "已自动切换最快镜像（" + wantWheel.Label + " / " + wantPyPI.Label + "）"
	} else {
		summary = "已自动切换为官方直连源"
	}
	if hook != nil && !r.IsMirrorManual() {
		hook(wantMirror, wantWheel.Host, wantPyPI.Host, summary)
	}
	return true, summary
}

// autoSelectWheelHost updates the active PyTorch wheel mirror when mirror mode
// is enabled and the user has not manually locked mirror settings. It intentionally
// does not broadcast mirrorChanged so in-flight wheel failover stays distinct from
// explicit user switches.
func (r *RuntimeManager) autoSelectWheelHost(host, summary string) bool {
	if r == nil || host == "" {
		return false
	}
	var target MirrorSite
	found := false
	for _, site := range WheelMirrors {
		if strings.EqualFold(site.Host, host) {
			target, found = site, true
			break
		}
	}
	if !found {
		return false
	}
	r.mu.Lock()
	if r.mirrorManual || !r.mirror || strings.EqualFold(r.wheelHost, target.Host) {
		r.mu.Unlock()
		return false
	}
	r.wheelHost = target.Host
	r.wheelURL = target.URL()
	on, wheelHost, indexHost, hook := r.mirror, r.wheelHost, r.indexHost, r.onAutoMirror
	r.mu.Unlock()
	if hook != nil && !r.IsMirrorManual() {
		hook(on, wheelHost, indexHost, summary)
	}
	return true
}

func (r *RuntimeManager) mirrorEnabled() bool {
	r.mu.Lock()
	defer r.mu.Unlock()
	return r.mirror
}

// Re-evaluate at every range boundary so a user can switch mid-download.
// All hosts use the same pinned manifest, cache key and final digest.
func (r *RuntimeManager) wheelSource(input string) string {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.mirror {
		return strings.ReplaceAll(input, officialWheels, r.wheelURL)
	}
	return input
}

// Go caches proxy environment variables on first use. Route each actual
// request, including retries after a settings change, by its destination.
func wheelProxy(req *http.Request) (*url.URL, error) {
	host := strings.TrimSuffix(req.URL.Hostname(), ".")
	if strings.EqualFold(host, sjtuAlias) || strings.EqualFold(host, sjtuS3Host) {
		return nil, nil
	}
	for _, site := range WheelMirrors {
		if strings.EqualFold(host, site.Host) {
			return nil, nil
		}
	}
	return http.ProxyFromEnvironment(req)
}

// Keep bypasses local to this child. Merge both spellings before exec.Cmd
// de-duplicates environment variable names on Windows.
func directHosts(env []string, hosts ...string) []string {
	result := make([]string, 0, len(env)+1)
	for _, entry := range env {
		key, value, _ := strings.Cut(entry, "=")
		if !strings.EqualFold(key, "NO_PROXY") {
			result = append(result, entry)
		} else if strings.TrimSpace(value) == "*" {
			return env
		} else if strings.TrimSpace(value) != "" {
			hosts = append(hosts, value)
		}
	}
	return append(result, "NO_PROXY="+strings.Join(hosts, ","))
}

func (r *RuntimeManager) pipEnv() []string {
	env := EnvWithManagedRuntime()
	// Avoid exhausting a slow proxy while uv opens many package requests.
	if os.Getenv("UV_CONCURRENT_DOWNLOADS") == "" {
		env = append(env, "UV_CONCURRENT_DOWNLOADS=4")
	}
	if os.Getenv("UV_HTTP_TIMEOUT") == "" && os.Getenv("HTTP_TIMEOUT") == "" {
		env = append(env, "UV_HTTP_TIMEOUT=120")
	}
	// A pinned wheel URL may have been selected immediately before the
	// user changed settings. Always route mirror hosts by destination.
	hosts := []string{"mirrors.tuna.tsinghua.edu.cn", sjtuAlias, sjtuS3Host, pythonMirrorHost}
	for _, sites := range []MirrorSites{WheelMirrors, PyPIMirrors} {
		for _, site := range sites {
			hosts = append(hosts, site.Host)
		}
	}
	env = directHosts(env, hosts...)
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.mirror {
		if os.Getenv("UV_DEFAULT_INDEX") == "" && os.Getenv("UV_INDEX_URL") == "" {
			env = append(env, "UV_DEFAULT_INDEX="+r.indexURL)
		}
		if os.Getenv("UV_PYTHON_INSTALL_MIRROR") == "" {
			env = append(env, "UV_PYTHON_INSTALL_MIRROR="+pythonMirror)
		}
	}
	return env
}

// Public weights only. Keep credentials out of third-party mirror requests.
func (r *RuntimeManager) ModelEnv(env []string) []string {
	endpoint := strings.TrimRight(os.Getenv("HF_ENDPOINT"), "/")
	if (r != nil && r.mirrorEnabled() && endpoint == "") || endpoint == mirrorHF {
		// HF Mirror redirects public weights to huggingface.co and its CDN.
		env = directHosts(env, hfHost, "huggingface.co", "hf.co")
		return append(env, "HF_ENDPOINT="+mirrorHF, "HF_HUB_DISABLE_IMPLICIT_TOKEN=1", "HF_HUB_DISABLE_XET=1")
	}
	return env
}

type Transfer struct {
	owner        *RuntimeManager
	key          string
	since, last  time.Time
	base         int64
	slow, failed bool
}

func (r *RuntimeManager) BeginDownload(key string) *Transfer {
	if r == nil {
		return nil
	}
	now := time.Now()
	d := &Transfer{owner: r, key: key, since: now, last: now}
	r.mu.Lock()
	r.transfers[key] = d
	r.mu.Unlock()
	if r.onChange != nil {
		r.onChange()
	}
	return d
}

// Byte counts come from completed wheel ranges. For uv and model tools
// without byte counts, an actual progress event resets the stall timer.
func (d *Transfer) Progress(bytes int64) {
	if d == nil {
		return
	}
	r := d.owner
	r.mu.Lock()
	defer r.mu.Unlock()
	initial := d.last == d.since && d.base == 0
	d.last = time.Now()
	elapsed := d.last.Sub(d.since)
	if initial && bytes > 0 && elapsed < slowWindow {
		// The first callback may include gigabytes restored from the range map.
		d.since, d.base = d.last, bytes
		return
	}
	if bytes == 0 || elapsed >= slowWindow {
		d.slow = bytes > 0 && float64(bytes-d.base)/elapsed.Seconds() < 512*1024
		d.since, d.base = d.last, bytes
	}
}

func (d *Transfer) Finish(err error) {
	if d == nil {
		return
	}
	r := d.owner
	r.mu.Lock()
	if r.transfers[d.key] == d {
		if !r.mirror && downloadError(err) {
			d.failed = true
		} else {
			delete(r.transfers, d.key)
		}
	}
	r.mu.Unlock()
	if r.onChange != nil {
		r.onChange()
	}
}

func downloadError(err error) bool {
	if err == nil || errors.Is(err, context.Canceled) {
		return false
	}
	s := strings.ToLower(err.Error())
	for _, text := range []string{"sha256 校验失败", "sha256 不匹配", "hash mismatch", "hashes do not match", "已取消", "no space", "permission denied", "access is denied"} {
		if strings.Contains(s, text) {
			return false
		}
	}
	for _, text := range []string{"download", "下载", "fetch", "http", "connection", "network", "connect", "timed out", "timeout", "dns", "unexpected eof", "offline", "proxy", "tls"} {
		if strings.Contains(s, text) {
			return true
		}
	}
	return false
}

// Called from the UI clock. Schedule one wake-up at the stall threshold,
// including when the child process stops producing progress altogether.
func (r *RuntimeManager) MirrorHint(now time.Time) (string, time.Duration) {
	r.mu.Lock()
	defer r.mu.Unlock()
	if r.mirror {
		return "", 0
	}
	var delay time.Duration
	var slow bool
	for _, d := range r.transfers {
		if d.failed {
			return "下载失败，可在设置中开启下载镜像后重试", 0
		}
		wait := d.last.Add(slowWindow).Sub(now)
		if d.slow || wait <= 0 {
			slow = true
		} else if delay == 0 || wait < delay {
			delay = wait
		}
	}
	if slow {
		return "下载较慢，可在设置中开启下载镜像", 0
	}
	return "", delay
}

func (r *RuntimeManager) DismissMirrorHint() {
	r.mu.Lock()
	defer r.mu.Unlock()
	clear(r.transfers)
}
