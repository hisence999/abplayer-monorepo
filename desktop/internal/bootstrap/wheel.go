package bootstrap

import (
	"context"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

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
		req, err := http.NewRequestWithContext(ctx, http.MethodHead, r.wheelSource(row[1]), nil)
		if err != nil {
			return "", false, err
		}
		resp, err := client.Do(req)
		if err != nil {
			return string(data), false, nil
		}
		resp.Body.Close()
		if resp.StatusCode != 200 || resp.ContentLength <= 0 || resp.ContentLength > 8<<30 || !strings.EqualFold(resp.Header.Get("Accept-Ranges"), "bytes") {
			return string(data), false, nil
		}
		if err = os.MkdirAll(dir, 0755); err != nil {
			return "", false, err
		}
		err = r.downloadRanges(ctx, client, row[1], dst, row[2], resp.ContentLength, 8<<20, func(done int64) {
			transfer.Progress(done)
			fraction := float64(done) / float64(resp.ContentLength)
			r.setStatus(Progress{Active: true, Service: "spatial", Stage: fmt.Sprintf("正在下载 CUDA 版 PyTorch · %.1f%%", 100*fraction), Fraction: 0.65 + 0.2*fraction})
		})
		if err != nil {
			return "", false, fmt.Errorf("下载 CUDA 版 PyTorch 失败: %w", err)
		}
		r.setStatus(Progress{Active: true, Service: "spatial", Stage: "正在安装 PC 3D 转换依赖…", Fraction: 0.85})
	}
	local := url.URL{Scheme: "file", Path: "/" + filepath.ToSlash(dst)}
	return strings.Replace(string(data), row[1], local.String(), 1), true, nil
}

func (r *RuntimeManager) downloadRanges(ctx context.Context, client *http.Client, src, dst, pin string, size, block int64, progress func(int64)) error {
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
	// A shared university mirror may rate-limit concurrent requests. Switching
	// on during an official download must not send all its workers there at once.
	var mirror sync.Mutex
	fetch := func(start, end int64) (int64, error) {
		target := r.wheelSource(src)
		if target != src {
			mirror.Lock()
			defer mirror.Unlock()
			target = r.wheelSource(src)
		}
		return downloadRange(ctx, client, target, f, start, end, size)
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
				for attempt := 0; attempt < 4; attempt++ {
					if attempt > 0 {
						select {
						case <-ctx.Done():
							return
						case <-time.After(time.Duration(attempt) * time.Second):
						}
					}
					n, err := fetch(cursor, end)
					cursor += n
					failure = err
					if failure == nil {
						break
					}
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

func downloadRange(ctx context.Context, client *http.Client, src string, file *os.File, start, end, total int64) (int64, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, src, nil)
	if err != nil {
		return 0, err
	}
	req.Header.Set("Range", fmt.Sprintf("bytes=%d-%d", start, end))
	resp, err := client.Do(req)
	if err != nil {
		return 0, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusPartialContent || resp.Header.Get("Content-Range") != fmt.Sprintf("bytes %d-%d/%d", start, end, total) {
		return 0, fmt.Errorf("无效的下载分段 HTTP %d", resp.StatusCode)
	}
	return io.CopyN(io.NewOffsetWriter(file, start), resp.Body, end-start+1)
}
