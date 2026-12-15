package bootstrap

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"slices"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

const (
	wheelProbeBytes        = 1 << 20 // 1 MiB throughput sample per candidate
	wheelProbeTimeout      = 2500 * time.Millisecond
	mirrorWheelConcurrency = 4
	minWheelSourceBPS      = 384 * 1024 // 384 KiB/s slow-source threshold
	wheelSlowGrace         = 15 * time.Second
	wheelSlowCheckEvery    = 5 * time.Second
)

var errWheelSourceSlow = errors.New("下载源速度过慢")

type wheelHTTPStatusError struct {
	code int
}

func (e wheelHTTPStatusError) Error() string {
	return fmt.Sprintf("无效的下载分段 HTTP %d", e.code)
}

type wheelCandidate struct {
	url   string
	host  string // empty for official source
	label string
	bps   float64
	total int64
}

// Restrict parallel transfers to the pinned multi-gigabyte Windows CUDA wheel.
// All other packages stay with uv, including when the server lacks range support.
var cudaWheel = regexp.MustCompile(`(?m)^torch @ (https://download-r2\.pytorch\.org/whl/cu128/torch-[a-zA-Z0-9.%_+-]+\.whl)#sha256=([0-9a-f]{64}) `)

// uv 0.11.17 accepts a direct URL with an incorrect hash fragment. Pass
// the same digest as a per-requirement flag, including when uv fetches the
// whole wheel because HEAD or range requests are unavailable.
var wheelPins = regexp.MustCompile(`(?m)^torch(?:vision)? @ \S+#sha256=([0-9a-f]{64}) [^\r\n]*`)

func (r *RuntimeManager) localRequirements(ctx context.Context, path string, transfer *Transfer) (string, error) {
	tmpl, _, err := r.localRequirementsTemplate(ctx, path, transfer)
	if err != nil || tmpl == "" {
		return "", err
	}
	return r.wheelSource(tmpl), nil
}

func (r *RuntimeManager) localRequirementsTemplate(ctx context.Context, path string, transfer *Transfer) (string, bool, error) {
	if runtime.GOOS != "windows" || runtime.GOARCH != "amd64" {
		return "", false, nil
	}
	data, err := os.ReadFile(path)
	if err != nil {
		return "", false, err
	}
	row := cudaWheel.FindStringSubmatch(string(data))
	if row == nil {
		return "", false, nil
	}
	data = wheelPins.ReplaceAll(data, []byte("$0 --hash=sha256:$1"))
	link, err := url.Parse(row[1])
	if err != nil {
		return "", false, err
	}
	dir := filepath.Join(RuntimeRoot(), "cache", "pinned", row[2])
	dst := filepath.Join(dir, filepath.Base(link.Path))
	if checkDigest(dst, row[2]) != nil {
		// Independent connections keep one slow proxy tunnel from stalling every range.
		protocols := new(http.Protocols)
		protocols.SetHTTP1(true)
		transport := &http.Transport{Protocols: protocols, Proxy: wheelProxy, MaxIdleConnsPerHost: 12, TLSHandshakeTimeout: 20 * time.Second, ResponseHeaderTimeout: 45 * time.Second}
		client := &http.Client{Transport: transport, Timeout: 3 * time.Minute}
		defer client.CloseIdleConnections()

		var totalSize int64
		var ranked []wheelCandidate
		if !r.IsMirrorManual() {
			r.setStatus(Progress{Active: true, Service: "spatial", Stage: "正在测速选择最快的 PyTorch 下载源…", Fraction: 0.02})
			if total, cands, ok := r.probeBestWheelSources(ctx, client, row[1]); ok {
				totalSize, ranked = total, cands
			}
		}
		if totalSize == 0 {
			req, err := http.NewRequestWithContext(ctx, http.MethodHead, r.wheelSource(row[1]), nil)
			if err != nil {
				return "", false, err
			}
			req.Header.Set("User-Agent", desktopUserAgent)
			resp, err := client.Do(req)
			if err != nil {
				return string(data), false, nil
			}
			resp.Body.Close()
			if resp.StatusCode != 200 || resp.ContentLength <= 0 || resp.ContentLength > 8<<30 || !strings.EqualFold(resp.Header.Get("Accept-Ranges"), "bytes") {
				return string(data), false, nil
			}
			totalSize = resp.ContentLength
		}
		if err = os.MkdirAll(dir, 0755); err != nil {
			return "", false, err
		}
		err = r.downloadRangesWithSources(ctx, client, row[1], dst, row[2], totalSize, 8<<20, ranked, wheelGuardOpts{
			minBPS:     minWheelSourceBPS,
			grace:      wheelSlowGrace,
			checkEvery: wheelSlowCheckEvery,
		}, func(done int64) {
			transfer.Progress(done)
			fraction := float64(done) / float64(totalSize)
			r.setStatus(Progress{Active: true, Service: "spatial", Stage: fmt.Sprintf("正在下载 CUDA 版 PyTorch · %.1f%%", 100*fraction), Fraction: fraction})
		})
		if err != nil {
			return "", false, fmt.Errorf("下载 CUDA 版 PyTorch 失败: %w", err)
		}
		r.setStatus(Progress{Active: true, Service: "spatial", Stage: "正在安装 PC 3D 转换依赖…", Fraction: 0.85})
	}
	local := url.URL{Scheme: "file", Path: "/" + filepath.ToSlash(dst)}
	return strings.Replace(string(data), row[1], local.String(), 1), true, nil
}

type wheelGuardOpts struct {
	minBPS     float64
	grace      time.Duration
	checkEvery time.Duration
}

func parseContentRangeTotal(header string) (int64, bool) {
	if !strings.HasPrefix(header, "bytes ") {
		return 0, false
	}
	_, totalStr, ok := strings.Cut(header, "/")
	if !ok {
		return 0, false
	}
	total, err := strconv.ParseInt(strings.TrimSpace(totalStr), 10, 64)
	if err != nil || total <= 0 || total > 8<<30 {
		return 0, false
	}
	return total, true
}

func probeWheelCandidate(ctx context.Context, client *http.Client, cand wheelCandidate, sampleBytes int64) (wheelCandidate, bool) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, cand.url, nil)
	if err != nil {
		return cand, false
	}
	req.Header.Set("User-Agent", desktopUserAgent)
	req.Header.Set("Range", fmt.Sprintf("bytes=0-%d", sampleBytes-1))
	start := time.Now()
	resp, err := client.Do(req)
	if err != nil {
		return cand, false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusPartialContent {
		return cand, false
	}
	total, ok := parseContentRangeTotal(resp.Header.Get("Content-Range"))
	if !ok {
		return cand, false
	}
	want := min(sampleBytes, total)
	n, err := io.CopyN(io.Discard, resp.Body, want)
	if n <= 0 {
		return cand, false
	}
	if n < want && ctx.Err() == nil && err != nil && !errors.Is(err, io.EOF) {
		return cand, false
	}
	elapsed := max(time.Since(start), time.Millisecond)
	cand.total = total
	cand.bps = float64(n) / elapsed.Seconds()
	return cand, true
}

func (r *RuntimeManager) probeBestWheelSources(ctx context.Context, client *http.Client, officialURL string) (int64, []wheelCandidate, bool) {
	if !strings.HasPrefix(officialURL, officialWheels) {
		return 0, nil, false
	}
	candidates := make([]wheelCandidate, 0, len(WheelMirrors)+1)
	for _, site := range WheelMirrors {
		candidates = append(candidates, wheelCandidate{
			url:   strings.Replace(officialURL, officialWheels, site.URL(), 1),
			host:  site.Host,
			label: site.Label,
		})
	}
	candidates = append(candidates, wheelCandidate{
		url:   officialURL,
		label: "官方源",
	})
	return r.rankWheelCandidates(ctx, client, candidates, wheelProbeBytes, wheelProbeTimeout)
}

func (r *RuntimeManager) rankWheelCandidates(ctx context.Context, client *http.Client, candidates []wheelCandidate, sampleBytes int64, timeout time.Duration) (int64, []wheelCandidate, bool) {
	pctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()

	results := make([]wheelCandidate, len(candidates))
	okFlags := make([]bool, len(candidates))
	var wg sync.WaitGroup
	for i, c := range candidates {
		wg.Add(1)
		go func(idx int, cand wheelCandidate) {
			defer wg.Done()
			results[idx], okFlags[idx] = probeWheelCandidate(pctx, client, cand, sampleBytes)
		}(i, c)
	}
	wg.Wait()
	if ctx.Err() != nil {
		return 0, nil, false
	}

	var mirrors []wheelCandidate
	var official wheelCandidate
	var hasOfficial bool
	var fastest wheelCandidate
	for i, ok := range okFlags {
		if !ok {
			continue
		}
		res := results[i]
		if res.bps > fastest.bps {
			fastest = res
		}
		if res.host == "" {
			official, hasOfficial = res, true
		} else {
			mirrors = append(mirrors, res)
		}
	}
	if fastest.total == 0 {
		return 0, nil, false
	}
	total := fastest.total
	mirrors = slices.DeleteFunc(mirrors, func(c wheelCandidate) bool { return c.total != total })
	if hasOfficial && official.total != total {
		hasOfficial = false
	}
	slices.SortFunc(mirrors, func(a, b wheelCandidate) int {
		switch {
		case a.bps > b.bps:
			return -1
		case a.bps < b.bps:
			return 1
		default:
			return 0
		}
	})

	var ordered []wheelCandidate
	if r.mirrorEnabled() {
		if len(mirrors) > 0 && (!hasOfficial || mirrors[0].bps >= minWheelSourceBPS || official.bps < mirrors[0].bps*2) {
			ordered = append(ordered, mirrors...)
			if hasOfficial {
				ordered = append(ordered, official)
			}
		} else {
			if hasOfficial {
				ordered = append(ordered, official)
			}
			ordered = append(ordered, mirrors...)
		}
	} else {
		preferMirror := len(mirrors) > 0 && (!hasOfficial || (mirrors[0].bps >= 1<<20 && official.bps < 2<<20 && mirrors[0].bps >= official.bps*2))
		if preferMirror {
			ordered = append(ordered, mirrors...)
			if hasOfficial {
				ordered = append(ordered, official)
			}
		} else {
			if hasOfficial {
				ordered = append(ordered, official)
			}
			ordered = append(ordered, mirrors...)
		}
	}
	if len(ordered) == 0 {
		return 0, nil, false
	}
	if ordered[0].host != "" && r.mirrorEnabled() && !r.IsMirrorManual() {
		r.autoSelectWheelHost(ordered[0].host, "已自动选择最快 PyTorch 源（"+ordered[0].label+"）")
	}
	return total, ordered, true
}

type wheelSourceRouter struct {
	rt           *RuntimeManager
	src          string
	mirrorCh     <-chan struct{}
	mu           sync.Mutex
	sources      []wheelCandidate
	idx          int
	userSwitched bool
}

func newWheelSourceRouter(rt *RuntimeManager, src string, sources []wheelCandidate) *wheelSourceRouter {
	return &wheelSourceRouter{
		rt:       rt,
		src:      src,
		mirrorCh: rt.mirrorWatch(),
		sources:  sources,
	}
}

func (w *wheelSourceRouter) current() (target string, isMirror bool, hasFallback bool) {
	w.mu.Lock()
	defer w.mu.Unlock()
	if !w.userSwitched && w.mirrorCh != nil {
		select {
		case <-w.mirrorCh:
			w.userSwitched = true
		default:
		}
	}
	if w.userSwitched || len(w.sources) == 0 || w.rt.IsMirrorManual() {
		u := w.rt.wheelSource(w.src)
		return u, u != w.src, false
	}
	cur := w.sources[w.idx]
	return cur.url, cur.host != "", w.idx+1 < len(w.sources)
}

func (w *wheelSourceRouter) failover(failedURL string) bool {
	w.mu.Lock()
	if w.userSwitched || len(w.sources) == 0 || w.rt.IsMirrorManual() {
		w.mu.Unlock()
		return false
	}
	if w.sources[w.idx].url != failedURL {
		// A sibling worker already rotated away from failedURL.
		w.mu.Unlock()
		return true
	}
	if w.idx+1 >= len(w.sources) {
		w.mu.Unlock()
		return false
	}
	w.idx++
	next := w.sources[w.idx]
	w.mu.Unlock()
	if next.host != "" && w.rt.mirrorEnabled() {
		w.rt.autoSelectWheelHost(next.host, "当前 PyTorch 下载源较慢，已自动切换至 "+next.label)
	}
	return true
}

func shouldFailoverWheelErr(err error) bool {
	if errors.Is(err, errWheelSourceSlow) || errors.Is(err, context.DeadlineExceeded) {
		return true
	}
	var netErr net.Error
	if errors.As(err, &netErr) && netErr.Timeout() {
		return true
	}
	var statusErr wheelHTTPStatusError
	if errors.As(err, &statusErr) {
		return statusErr.code == http.StatusForbidden ||
			statusErr.code == http.StatusNotFound ||
			statusErr.code == http.StatusTooManyRequests ||
			statusErr.code >= 500
	}
	return false
}

func (r *RuntimeManager) downloadRanges(ctx context.Context, client *http.Client, src, dst, pin string, size, block int64, progress func(int64)) error {
	return r.downloadRangesWithSources(ctx, client, src, dst, pin, size, block, nil, wheelGuardOpts{}, progress)
}

func (r *RuntimeManager) downloadRangesWithSources(ctx context.Context, client *http.Client, src, dst, pin string, size, block int64, sources []wheelCandidate, guard wheelGuardOpts, progress func(int64)) error {
	ctx, cancel := context.WithCancelCause(ctx)
	defer cancel(nil)
	// The cache directory is keyed by SHA256. Treat saved ranges as untrusted
	// until the entire staged file passes checkDigest.
	part, state := dst+".part", dst+".ranges"
	f, err := os.OpenFile(part, os.O_CREATE|os.O_RDWR, 0600)
	if err != nil {
		return err
	}
	defer f.Close()
	ready := make([]byte, (size+block-1)/block)
	if info, err := f.Stat(); err == nil && info.Size() == size {
		if saved, err := os.ReadFile(state); err == nil && len(saved) == len(ready) {
			copy(ready, saved)
		}
	}
	if err = f.Truncate(size); err != nil {
		return err
	}
	if err = os.WriteFile(state, ready, 0600); err != nil {
		return err
	}
	var next atomic.Int64
	var wg sync.WaitGroup
	var mu sync.Mutex
	router := newWheelSourceRouter(r, src, sources)
	// Cap mirror concurrency to a polite 4 streams (instead of 12) to stay fast
	// without triggering university mirror rate limits.
	mirrorSem := make(chan struct{}, mirrorWheelConcurrency)
	fetch := func(start, end int64) (int64, string, error) {
		target, isMirror, hasFallback := router.current()
		if isMirror {
			select {
			case mirrorSem <- struct{}{}:
				defer func() { <-mirrorSem }()
			case <-ctx.Done():
				return 0, target, ctx.Err()
			}
			target, _, hasFallback = router.current()
		}
		g := wheelGuardOpts{}
		if hasFallback && guard.minBPS > 0 && guard.grace > 0 {
			g = guard
		}
		n, err := downloadRangeGuarded(ctx, client, target, f, start, end, size, g)
		return n, target, err
	}
	var done int64
	for i, complete := range ready {
		if complete == 1 {
			done += min(block, size-int64(i)*block)
		}
	}
	if done > 0 {
		progress(done)
	}
	maxAttempts := 4 + len(sources)
	for range 12 {
		wg.Go(func() {
			for ctx.Err() == nil {
				start := next.Add(block) - block
				if start >= size {
					return
				}
				if ready[start/block] == 1 {
					continue
				}
				end := min(start+block, size) - 1
				var failure error
				cursor := start
				backoff := 0
				for attempt := 0; attempt < maxAttempts; attempt++ {
					if backoff > 0 {
						select {
						case <-ctx.Done():
							return
						case <-time.After(time.Duration(min(backoff, 3)) * time.Second):
						}
					}
					n, target, err := fetch(cursor, end)
					cursor += n
					failure = err
					if failure == nil {
						break
					}
					if ctx.Err() != nil {
						return
					}
					if shouldFailoverWheelErr(err) && router.failover(target) {
						backoff = 0
						continue
					}
					backoff++
				}
				if failure != nil {
					cancel(failure)
					return
				}
				mu.Lock()
				ready[start/block] = 1
				if err := os.WriteFile(state, ready, 0600); err != nil {
					mu.Unlock()
					cancel(err)
					return
				}
				done += end - start + 1
				progress(done)
				mu.Unlock()
			}
		})
	}
	wg.Wait()
	if err := context.Cause(ctx); err != nil {
		return err
	}
	if err = f.Close(); err != nil {
		return err
	}
	if err = checkDigest(f.Name(), pin); err != nil {
		os.Remove(state)
		os.Remove(part)
		return err
	}
	if err = os.Rename(part, dst); err != nil {
		return err
	}
	os.Remove(state)
	return nil
}

type countingWriter struct {
	w io.Writer
	n *atomic.Int64
}

func (c countingWriter) Write(p []byte) (int, error) {
	n, err := c.w.Write(p)
	if n > 0 {
		c.n.Add(int64(n))
	}
	return n, err
}

func downloadRange(ctx context.Context, client *http.Client, src string, file *os.File, start, end, total int64) (int64, error) {
	return downloadRangeGuarded(ctx, client, src, file, start, end, total, wheelGuardOpts{})
}

func downloadRangeGuarded(ctx context.Context, client *http.Client, src string, file *os.File, start, end, total int64, guard wheelGuardOpts) (int64, error) {
	reqCtx, cancel := context.WithCancel(ctx)
	defer cancel()
	req, err := http.NewRequestWithContext(reqCtx, http.MethodGet, src, nil)
	if err != nil {
		return 0, err
	}
	req.Header.Set("User-Agent", desktopUserAgent)
	req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", start, end))
	resp, err := client.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusPartialContent || resp.Header.Get("Content-Range") != fmt.Sprintf("bytes %d-%d/%d", start, end, total) {
		return 0, wheelHTTPStatusError{code: resp.StatusCode}
	}
	var readBytes atomic.Int64
	var slowTriggered atomic.Bool
	if guard.minBPS > 0 && guard.grace > 0 {
		checkEvery := guard.checkEvery
		if checkEvery <= 0 {
			checkEvery = guard.grace
		}
		stopWatch := make(chan struct{})
		watchDone := make(chan struct{})
		bodyStart := time.Now()
		go func() {
			defer close(watchDone)
			timer := time.NewTimer(guard.grace)
			defer timer.Stop()
			select {
			case <-stopWatch:
				return
			case <-reqCtx.Done():
				return
			case <-timer.C:
			}
			for {
				elapsed := max(time.Since(bodyStart), time.Millisecond)
				if float64(readBytes.Load())/elapsed.Seconds() < guard.minBPS {
					slowTriggered.Store(true)
					cancel()
					return
				}
				timer.Reset(checkEvery)
				select {
				case <-stopWatch:
					return
				case <-reqCtx.Done():
					return
				case <-timer.C:
				}
			}
		}()
		defer func() {
			close(stopWatch)
			<-watchDone
		}()
	}
	dst := io.Writer(io.NewOffsetWriter(file, start))
	if guard.minBPS > 0 && guard.grace > 0 {
		dst = countingWriter{w: dst, n: &readBytes}
	}
	n, err := io.CopyN(dst, resp.Body, end-start+1)
	if err != nil && slowTriggered.Load() && ctx.Err() == nil {
		return n, errWheelSourceSlow
	}
	return n, err
}
