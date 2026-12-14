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
