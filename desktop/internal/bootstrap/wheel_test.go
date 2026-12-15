package bootstrap

import (
	"bytes"
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

func TestPinnedWheelRanges(t *testing.T) {
	data := bytes.Repeat([]byte("abcdefghi"), 8193)
	pin := fmt.Sprintf("%x", sha256.Sum256(data))
	var retried atomic.Bool
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Range") == "bytes=0-4095" && !retried.Swap(true) {
			http.Error(w, "retry", 503)
			return
		}
		http.ServeContent(w, r, "torch.whl", time.Time{}, bytes.NewReader(data))
	}))
	defer s.Close()
	dir := t.TempDir()
	dst := filepath.Join(dir, "torch.whl")
	var done int64
	rt := NewRuntimeManager(nil)
	err := rt.downloadRanges(t.Context(), s.Client(), s.URL, dst, pin, int64(len(data)), 4096, func(n int64) {
		if n <= done {
			t.Error("nonmonotonic progress")
		}
		done = n
	})
	got, e := os.ReadFile(dst)
	if err != nil || e != nil || !bytes.Equal(got, data) || done != int64(len(data)) || !retried.Load() {
		t.Fatal(err, e, done)
	}
	err = rt.downloadRanges(t.Context(), s.Client(), s.URL, dst, strings.Repeat("0", 64), int64(len(data)), 4096, func(int64) {})
	if err == nil || !strings.Contains(err.Error(), "SHA256") {
		t.Fatal(err)
	}
	files, _ := os.ReadDir(dir)
	if len(files) != 1 || files[0].Name() != "torch.whl" {
		t.Fatal("incomplete download exposed")
	}
}

type wheelRoundTrip func(*http.Request) (*http.Response, error)

func (fn wheelRoundTrip) RoundTrip(req *http.Request) (*http.Response, error) {
	return fn(req)
}

func TestPinnedWheelResumesMissingBytes(t *testing.T) {
	data := []byte("abcdefghijkl")
	pin := fmt.Sprintf("%x", sha256.Sum256(data))
	dst := filepath.Join(t.TempDir(), "torch.whl")
	// Two non-adjacent blocks were finished before the installer was closed.
	if err := os.WriteFile(dst+".part", []byte("abcd____ijkl"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(dst+".ranges", []byte{1, 0, 1}, 0600); err != nil {
		t.Fatal(err)
	}
	var requests atomic.Int32
	rt := NewRuntimeManager(nil)
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch requests.Add(1) {
		case 1:
			rt.SetDownloadMirror(true, "", "")
			if got := r.Header.Get("Range"); got != "bytes=4-7" {
				t.Error(got)
			}
			w.Header().Set("Content-Range", "bytes 4-7/12")
			w.Header().Set("Content-Length", "4")
			w.WriteHeader(http.StatusPartialContent)
			w.Write(data[4:6]) // Simulate a dropped connection mid-block.
		case 2:
			if got := r.Header.Get("Range"); got != "bytes=6-7" {
				t.Error(got)
			}
			http.ServeContent(w, r, "torch.whl", time.Time{}, bytes.NewReader(data))
		default:
			t.Error("retried completed range")
		}
	}))
	defer s.Close()
	client := &http.Client{Transport: wheelRoundTrip(func(req *http.Request) (*http.Response, error) {
		want := officialWheels
		if requests.Load() > 0 {
			want = WheelMirrors[0].URL()
		}
		if req.URL.String() != want+"torch.whl" {
			t.Errorf("wrong wheel source %s", req.URL)
		}
		local := req.Clone(req.Context())
		local.URL.Scheme, local.URL.Host = "http", s.Listener.Addr().String()
		return s.Client().Transport.RoundTrip(local)
	})}
	var progress []int64
	if err := rt.downloadRanges(t.Context(), client, officialWheels+"torch.whl", dst, pin, 12, 4, func(n int64) {
		progress = append(progress, n)
	}); err != nil {
		t.Fatal(err)
	}
	if len(progress) != 2 || progress[0] != 8 || progress[1] != 12 || requests.Load() != 2 {
		t.Fatal(progress, requests.Load())
	}
	if err := checkDigest(dst, pin); err != nil {
		t.Fatal(err)
	}
}

func TestRangeRejectsWrongOffset(t *testing.T) {
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Range", "bytes 2-3/4")
		w.WriteHeader(206)
		w.Write([]byte("ab"))
	}))
	defer s.Close()
	f, err := os.CreateTemp(t.TempDir(), "test")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if _, err := downloadRange(t.Context(), s.Client(), s.URL, f, 0, 1, 4); err == nil {
		t.Fatal("wrong offset accepted")
	}
}

func TestPinnedWheelCache(t *testing.T) {
	if runtime.GOOS != "windows" || runtime.GOARCH != "amd64" {
		t.Skip("Windows x64 wheel")
	}
	t.Setenv("ABPLAYER_DATA_DIR", t.TempDir())
	root := filepath.Join("..", "..", "..", "services", "spatial", "requirements.txt")
	data, err := os.ReadFile(root)
	if err != nil {
		t.Fatal(err)
	}
	row := cudaWheel.FindStringSubmatch(string(data))
	if len(row) != 3 {
		t.Fatal("missing pinned CUDA wheel")
	}
	pin := fmt.Sprintf("%x", sha256.Sum256([]byte("cache")))
	dir := filepath.Join(RuntimeRoot(), "cache", "pinned", pin)
	if err := os.MkdirAll(dir, 0700); err != nil {
		t.Fatal(err)
	}
	name := strings.ReplaceAll(filepath.Base(row[1]), "%2B", "+")
	if err := os.WriteFile(filepath.Join(dir, name), []byte("cache"), 0600); err != nil {
		t.Fatal(err)
	}
	req := filepath.Join(dir, "requirements.txt")
	if err := os.WriteFile(req, bytes.Replace(data, []byte(row[2]), []byte(pin), 1), 0600); err != nil {
		t.Fatal(err)
	}
	input, err := NewRuntimeManager(nil).localRequirements(t.Context(), req, nil)
	if err != nil || !strings.Contains(input, "torch @ file:///") || !strings.Contains(input, name+"#sha256="+pin) || !strings.Contains(input, "torchvision @ https://") {
		t.Fatal("bad wheel selection", err)
	}
	for _, on := range []bool{false, true} {
		rt := NewRuntimeManager(nil)
		rt.SetDownloadMirror(on, "", "")
		input, err := rt.localRequirements(t.Context(), req, nil)
		if err != nil || strings.Count(input, " --hash=sha256:") != 2 {
			t.Fatal("both wheels must have explicit uv hashes", err)
		}
		for _, line := range strings.Split(input, "\n") {
			if _, rest, ok := strings.Cut(line, "#sha256="); ok {
				hash, _, _ := strings.Cut(rest, " ")
				if !strings.HasSuffix(strings.TrimSpace(line), " --hash=sha256:"+hash) {
					t.Fatal("URL and uv hash disagree", line)
				}
			}
		}
	}
}

func TestWheelRequestsSendDesktopUserAgent(t *testing.T) {
	data := bytes.Repeat([]byte("0123456789abcdef"), 1024)
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("User-Agent") != desktopUserAgent {
			http.Error(w, "blocked default go user-agent", http.StatusTooManyRequests)
			return
		}
		http.ServeContent(w, r, "torch.whl", time.Time{}, bytes.NewReader(data))
	}))
	defer s.Close()

	cand, ok := probeWheelCandidate(t.Context(), s.Client(), wheelCandidate{url: s.URL, host: "mirrors.nju.edu.cn", label: "南京大学"}, 4096)
	if !ok || cand.total != int64(len(data)) || cand.bps <= 0 {
		t.Fatalf("probeWheelCandidate failed with custom UA: ok=%v cand=%+v", ok, cand)
	}

	f, err := os.CreateTemp(t.TempDir(), "ua-range")
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	if n, err := downloadRange(t.Context(), s.Client(), s.URL, f, 0, 1023, int64(len(data))); err != nil || n != 1024 {
		t.Fatalf("downloadRange failed with custom UA: n=%d err=%v", n, err)
	}
}

func TestRankWheelCandidatesPrefersHigherThroughput(t *testing.T) {
	payload := bytes.Repeat([]byte("A"), 64*1024)
	slowSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Range", fmt.Sprintf("bytes 0-65535/%d", len(payload)))
		w.Header().Set("Content-Length", "65536")
		w.WriteHeader(http.StatusPartialContent)
		flusher, _ := w.(http.Flusher)
		for off := 0; off < len(payload); off += 2048 {
			if _, err := w.Write(payload[off : off+2048]); err != nil {
				return
			}
			if flusher != nil {
				flusher.Flush()
			}
			select {
			case <-r.Context().Done():
				return
			case <-time.After(15 * time.Millisecond):
			}
		}
	}))
	defer slowSrv.Close()

	fastSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(25 * time.Millisecond) // higher TTFB than slowSrv, much higher throughput
		http.ServeContent(w, r, "torch.whl", time.Time{}, bytes.NewReader(payload))
	}))
	defer fastSrv.Close()

	rt := NewRuntimeManager(nil)
	rt.SetDownloadMirror(true, "mirrors.aliyun.com", "mirrors.ustc.edu.cn")
	var hookWheel string
	rt.SetAutoMirrorHook(func(on bool, wheelHost, indexHost, summary string) {
		hookWheel = wheelHost
	})
	total, ordered, ok := rt.rankWheelCandidates(t.Context(), fastSrv.Client(), []wheelCandidate{
		{url: slowSrv.URL, host: "mirrors.aliyun.com", label: "阿里云"},
		{url: fastSrv.URL, host: "mirrors.nju.edu.cn", label: "南京大学"},
	}, int64(len(payload)), 250*time.Millisecond)
	if !ok || total != int64(len(payload)) || len(ordered) != 2 {
		t.Fatalf("unexpected rank result: ok=%v total=%d ordered=%+v", ok, total, ordered)
	}
	if ordered[0].host != "mirrors.nju.edu.cn" {
		t.Fatalf("expected faster throughput host mirrors.nju.edu.cn first, got %+v", ordered)
	}
	if hookWheel != "mirrors.nju.edu.cn" {
		t.Fatalf("expected autoSelectWheelHost to update mirror to mirrors.nju.edu.cn, got %q", hookWheel)
	}
}

func TestWheelFailoverOnSlowSourceAndBoundedMirrorConcurrency(t *testing.T) {
	data := bytes.Repeat([]byte("abcdefgh"), 8*1024) // 64 KiB (8 blocks of 8 KiB)
	pin := fmt.Sprintf("%x", sha256.Sum256(data))

	var slowHits atomic.Int32
	slowSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		slowHits.Add(1)
		rng := strings.TrimPrefix(r.Header.Get("Range"), "bytes=")
		startStr, endStr, _ := strings.Cut(rng, "-")
		var start, end int
		_, _ = fmt.Sscanf(startStr, "%d", &start)
		_, _ = fmt.Sscanf(endStr, "%d", &end)
		if end < start || end >= len(data) {
			end = min(start+8191, len(data)-1)
		}
		w.Header().Set("Content-Range", fmt.Sprintf("bytes %d-%d/%d", start, end, len(data)))
		w.Header().Set("Content-Length", fmt.Sprintf("%d", end-start+1))
		w.WriteHeader(http.StatusPartialContent)
		if flusher, ok := w.(http.Flusher); ok {
			_, _ = w.Write(data[start:min(start+16, end+1)])
			flusher.Flush()
		}
		<-r.Context().Done()
	}))
	defer slowSrv.Close()

	var inFlight, maxInFlight atomic.Int32
	fastSrv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		cur := inFlight.Add(1)
		for {
			prev := maxInFlight.Load()
			if cur <= prev || maxInFlight.CompareAndSwap(prev, cur) {
				break
			}
		}
		time.Sleep(40 * time.Millisecond)
		http.ServeContent(w, r, "torch.whl", time.Time{}, bytes.NewReader(data))
		inFlight.Add(-1)
	}))
	defer fastSrv.Close()

	rt := NewRuntimeManager(nil)
	rt.SetDownloadMirror(true, "mirrors.aliyun.com", "mirrors.ustc.edu.cn")
	var hookWheel string
	rt.SetAutoMirrorHook(func(on bool, wheelHost, indexHost, summary string) {
		hookWheel = wheelHost
	})

	dst := filepath.Join(t.TempDir(), "torch.whl")
	sources := []wheelCandidate{
		{url: slowSrv.URL, host: "mirrors.aliyun.com", label: "阿里云"},
		{url: fastSrv.URL, host: "mirrors.nju.edu.cn", label: "南京大学"},
	}
	err := rt.downloadRangesWithSources(t.Context(), fastSrv.Client(), officialWheels+"torch.whl", dst, pin, int64(len(data)), 8192, sources, wheelGuardOpts{
		minBPS:     64 * 1024,
		grace:      80 * time.Millisecond,
		checkEvery: 40 * time.Millisecond,
	}, func(int64) {})
	if err != nil {
		t.Fatalf("expected failover to fast mirror to succeed, got %v", err)
	}
	if slowHits.Load() == 0 {
		t.Fatal("expected initial source to be tried before failover")
	}
	if got := maxInFlight.Load(); got < 2 || got > mirrorWheelConcurrency {
		t.Fatalf("expected bounded mirror concurrency in [2,%d], got %d", mirrorWheelConcurrency, got)
	}
	if hookWheel != "mirrors.nju.edu.cn" {
		t.Fatalf("expected auto failover hook to persist mirrors.nju.edu.cn, got %q", hookWheel)
	}
}
