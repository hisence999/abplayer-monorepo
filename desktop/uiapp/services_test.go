package uiapp

import (
	"context"
	"encoding/json"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"slices"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/spatial"
)

func TestServiceTimeoutsAreIndependent(t *testing.T) {
	for _, slow := range []string{"/api/health", "/api/spatial/health"} {
		t.Run(slow, func(t *testing.T) {
			a := newPairingTestApp(t)
			avmHealth, spatialHealth := a.avmHealth, a.spatialHealth
			a.avmOnline, a.spatialOnline = false, false
			started := make(chan struct{})
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				if r.URL.Path == slow {
					close(started)
					<-r.Context().Done()
					return
				}
				switch r.URL.Path {
				case "/api/health":
					_ = json.NewEncoder(w).Encode(avmHealth)
				case "/api/server/info":
					fmt.Fprintf(w, `{"port":%s,"access_token":"synthetic"}`, strings.Split(r.Host, ":")[1])
				case "/api/spatial/health":
					_ = json.NewEncoder(w).Encode(spatialHealth)
				default:
					t.Errorf("unexpected request: %s", r.URL.Path)
				}
			}))
			defer srv.Close()
			a.settings.AvmPort = srv.Listener.Addr().(*net.TCPAddr).Port
			a.avmManager.Configure("", a.settings.AvmPort)
			a.spatialClient = spatial.NewClient(srv.URL)
			done := make(chan struct{})
			go func() {
				a.refreshBindings(context.Background(), false)
				close(done)
			}()
			select {
			case <-started:
			case <-time.After(time.Second):
				t.Fatal("slow probe did not start")
			}
			fastOnline := func() bool {
				a.mu.Lock()
				defer a.mu.Unlock()
				if slow == "/api/health" {
					return a.spatialOnline && !a.avmOnline
				}
				return a.avmOnline && !a.spatialOnline && a.avmInfo.AccessToken == "synthetic"
			}
			for until := time.Now().Add(time.Second); !fastOnline() && time.Now().Before(until); {
				time.Sleep(time.Millisecond)
			}
			if !fastOnline() {
				t.Fatal("fast probe blocked by slow service")
			}
			select {
			case <-done:
				if !fastOnline() {
					t.Fatal("timeout overwrote the other service's result")
				}
			case <-time.After(3500 * time.Millisecond):
				t.Fatal("slow service did not time out")
			}
		})
	}
}

func TestQueuePollUsesOnlyEmbeddedMetrics(t *testing.T) {
	a := newPairingTestApp(t)
	var requests atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet || r.URL.Path != "/api/spatial/items" {
			t.Errorf("unexpected request %s %s", r.Method, r.URL.Path)
			http.NotFound(w, r)
			return
		}
		if requests.Add(1) > 1 {
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		resp := spatial.ItemsResponse{}
		for i := 0; i < 16; i++ {
			item := spatial.Item{ID: fmt.Sprint(i), Status: "ready_partial", Metrics: spatial.JobMetrics{Stage: "prewarmed_idle", EncodeFPS: 120}}
			if i < 4 {
				item.Metrics.Stage = "rendering"
				item.Metrics.EncodeFPS = 40 + float64(i)
			}
			resp.Items = append(resp.Items, item)
		}
		_ = json.NewEncoder(w).Encode(resp)
	}))
	defer srv.Close()
	a.spatialClient = spatial.NewClient(srv.URL)
	a.fpsHistory = []float64{43, 43, 0}
	a.refreshItems()
	if requests.Load() != 1 || len(a.queue.items) != 16 || len(a.queue.active) != 4 || a.fpsHistory[2] != 43 {
		t.Fatalf("queue poll requests=%d items=%d fps=%v", requests.Load(), len(a.queue.items), a.fpsHistory)
	}
	next := spatial.ItemsResponse{Items: slices.Clone(a.queue.items)}
	next.Items[0].Metrics.UpdatedAt = 123
	a.fpsHistory = []float64{43, 43, 43}
	if a.applyItemsLocked(next) {
		t.Fatal("unchanged UI state requested a redraw")
	}
	a.removeItems(a.spatialClient, []string{"0", "4"})
	a.refreshItems()
	if next.Items[0].ID != "0" || next.Items[4].ID != "4" {
		t.Fatal("removal mutated an in-use snapshot")
	}
	if len(a.queue.items) != 14 || slices.ContainsFunc(a.queue.items, func(it spatial.Item) bool { return it.ID == "0" || it.ID == "4" }) {
		t.Fatal("deleted item metrics survived a failed list refresh")
	}
}

func TestClearPromptExcludesPinnedAndInFlight(t *testing.T) {
	estimate := clearPrompt([]spatial.Item{
		{Status: "ready_full", Metrics: spatial.JobMetrics{DiskBytes: 2048}},
		{Status: "error", Metrics: spatial.JobMetrics{DiskBytes: 1024}},
		{Status: "ready_full", Retained: true, Metrics: spatial.JobMetrics{DiskBytes: 1024}},
		{Status: "ready_partial", Metrics: spatial.JobMetrics{DiskBytes: 1024}},
		{Status: "queued"},
	})
	if !strings.Contains(estimate, "2 项") || !strings.Contains(estimate, "3 KB") {
		t.Fatal(estimate)
	}
	if msg := clearPrompt([]spatial.Item{{Status: "error"}}); !strings.Contains(msg, "容量待更新") {
		t.Fatal(msg)
	}
}

func TestSettingTextInputDebouncesAndFlushes(t *testing.T) {
	a := newPairingTestApp(t)
	a.tab = TabCache
	a.settingsOpen = true
	tester := ui.NewTester(a.View(), 960, 650)
	focus := func(label string) {
		t.Helper()
		r, ok := tester.Find(label)
		if !ok {
			t.Fatalf("missing field %s", label)
		}
		tester.ClickAt(r.X+r.W+25, r.Y+r.H/2)
		if active, _ := tester.TextInputActive(); !active {
			t.Fatalf("could not focus %s", label)
		}
	}
	focus("更新仓库")
	tester.Type("owner")
	tester.Advance(settingsDebounce - time.Millisecond)
	tester.Type("/repo")
	tester.Advance(50 * time.Millisecond)
	if a.settings.GitHubRepo != "" || a.draft.value != "owner/repo" {
		t.Fatalf("edit bypassed draft: repo=%q draft=%+v", a.settings.GitHubRepo, a.draft)
	}
	if _, err := os.Stat(config.SettingsPath()); !os.IsNotExist(err) {
		t.Fatalf("unexpected per-keystroke write: %v", err)
	}
	tester.Advance(settingsDebounce)
	if a.settings.GitHubRepo != "owner/repo" {
		t.Fatal("idle draft not committed")
	}
	tester.Type("-next")
	tester.Key(0, ui.KeyEnter)
	if a.settings.GitHubRepo != "owner/repo-next" {
		t.Fatal("enter did not commit")
	}
	focus("更新仓库")
	tester.Type("x")
	blurred := a.draft.value
	if err := tester.Click("展开高级选项"); err != nil {
		t.Fatal(err)
	}
	if blurred == "" || a.settings.GitHubRepo != blurred {
		t.Fatalf("blur lost draft: %q", blurred)
	}
	focus("更新仓库")
	tester.Type("x")
	wantRepo := a.draft.value
	a.Shutdown()
	saved, err := config.Load()
	if err != nil || wantRepo == "" || saved.GitHubRepo != wantRepo {
		t.Fatalf("shutdown lost pending settings: %v repo=%q", err, saved.GitHubRepo)
	}
}

func TestCacheModesAndDeviceState(t *testing.T) {
	a := newPairingTestApp(t)
	if a.jobMode != spatial.Full {
		t.Fatalf("default local video submit mode must be spatial.Full, got %q", a.jobMode)
	}
	a.tab = TabCache
	a.queue = snapshotQueue([]spatial.Item{
		{ID: "clip", Status: "ready_partial", Metrics: spatial.JobMetrics{Stage: "prewarmed_idle"}},
		{ID: "next", Status: "buffering", Mode: spatial.Priority, Metrics: spatial.JobMetrics{Stage: "rendering"}},
	})
	tester := ui.NewTester(a.View(), 820, 540)
	for _, text := range []string{"未检测", "已预热 · 等待播放", "优先转换中", "清理未固定"} {
		if !tester.HasText(text) {
			t.Fatalf("missing %s: %v", text, tester.Texts())
		}
	}
	if tester.HasText("提交视频") {
		t.Fatalf("submit video entry must be moved out of cache page: %v", tester.Texts())
	}
	a.tab = TabSpatial
	tester.Frame()
	if !tester.HasText("提交视频") || !tester.HasText("完整转换") {
		t.Fatalf("3D conversion page missing primary submit video controls: %v", tester.Texts())
	}
	for _, mode := range []spatial.JobMode{spatial.Prewarm, spatial.Full, spatial.Priority, spatial.Auto} {
		if err := tester.Click(jobModeLabel(a.jobMode)); err != nil {
			t.Fatal(err)
		}
		if err := tester.Click(jobModeLabel(mode)); err != nil {
			t.Fatal(err)
		}
		if a.jobMode != mode {
			t.Fatalf("selected %q, want %q", a.jobMode, mode)
		}
	}
	a.spatialOnline = false
	a.spatialHealth = spatial.HealthResponse{EngineState: "error", WorkerAlive: false}
	tester.Frame()
	if !tester.HasText("转换工作线程已停止，请重启服务") {
		t.Fatal("missing worker failure status")
	}
}

func TestDefaultLocalSubmitRequestsFullConversionWithoutRetain(t *testing.T) {
	a := newPairingTestApp(t)
	if a.jobMode != spatial.Full {
		t.Fatalf("expected default jobMode=full, got %q", a.jobMode)
	}
	gotBodyCh := make(chan map[string]any, 1)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/spatial/jobs":
			var body map[string]any
			if err := json.NewDecoder(r.Body).Decode(&body); err != nil {
				t.Errorf("decode job body: %v", err)
				w.WriteHeader(400)
				return
			}
			gotBodyCh <- body
			_ = json.NewEncoder(w).Encode(spatial.Item{ID: "full-1", Title: "sample", Mode: spatial.Full, Retained: false})
		case r.Method == http.MethodGet && r.URL.Path == "/api/spatial/items":
			_ = json.NewEncoder(w).Encode(spatial.ItemsResponse{
				Items: []spatial.Item{{ID: "full-1", Title: "sample", Mode: spatial.Full, Retained: false}},
			})
		default:
			t.Errorf("unexpected request %s %s", r.Method, r.URL.Path)
			http.NotFound(w, r)
		}
	}))
	defer srv.Close()
	a.tab = TabSpatial
	a.spatialClient = spatial.NewClient(srv.URL)
	a.spatialManaged = func() bool { return true }
	a.openDialog = func(opts mygo.OpenDialogOptions) ([]string, error) {
		return []string{`D:\Videos\sample.mp4`}, nil
	}
	screen := ui.NewTester(a.View(), 960, 650)
	click(t, screen, "提交视频")
	var gotBody map[string]any
	select {
	case gotBody = <-gotBodyCh:
	case <-time.After(3 * time.Second):
		t.Fatal("clicking 提交视频 did not invoke POST /api/spatial/jobs")
	}
	if gotBody["source"] != "local" || gotBody["uri"] != `D:\Videos\sample.mp4` ||
		gotBody["mode"] != string(spatial.Full) || gotBody["quality_preset"] != "quality" ||
		gotBody["render_profile"] != "offline" ||
		gotBody["library_id"] != a.avmHealth.LibraryID {
		t.Fatalf("unexpected POST /api/spatial/jobs payload: %v", gotBody)
	}
	if _, hasRetained := gotBody["retained"]; hasRetained {
		t.Fatalf("active full conversion must remain independent of permanent pin/retain: body=%v", gotBody)
	}
	texts := strings.Join(screen.Texts(), "\n")
	if !strings.Contains(texts, "实时边转边看：最高每眼 1080P") || !strings.Contains(texts, "最高每眼 1440P（5120×1440）") {
		t.Fatalf("models page missing realtime vs offline explanation: %s", texts)
	}
	a.mu.Lock()
	a.jobMode = spatial.Prewarm
	a.mu.Unlock()
	prewarmTexts := strings.Join(ui.NewTester(a.View(), 960, 650).Texts(), "\n")
	if !strings.Contains(prewarmTexts, "预热/自动走实时策略") {
		t.Fatalf("models page hint did not switch for prewarm mode: %s", prewarmTexts)
	}
	a.mu.Lock()
	a.jobMode = spatial.Full
	a.queue = snapshotQueue([]spatial.Item{
		{ID: "off-1", Title: "Movie4K", Status: "ready_full", Progress: 1, Width: 5120, Height: 1440, RenderProfile: "offline", DurationSeconds: 60, BufferedSeconds: 60},
		{ID: "rt-1", Title: "ClipRT", Status: "ready_partial", Progress: 0.5, Width: 3840, Height: 1080, RenderProfile: "realtime", DurationSeconds: 60, BufferedSeconds: 30},
	})
	a.tab = TabCache
	a.mu.Unlock()
	cacheTexts := strings.Join(ui.NewTester(a.View(), 960, 650).Texts(), "\n")
	if !strings.Contains(cacheTexts, "离线 5120×1440") || !strings.Contains(cacheTexts, "实时 3840×1080") {
		t.Fatalf("cache queue missing render profile/resolution tags: %s", cacheTexts)
	}
	a.mu.Lock()
	a.tab = TabSpatial
	a.mu.Unlock()
	screen = ui.NewTester(a.View(), 960, 650)
	click(t, screen, "快速 3D")
	click(t, screen, "提交视频")
	select {
	case gotBody = <-gotBodyCh:
	case <-time.After(3 * time.Second):
		t.Fatal("clicking 提交视频 after switching to 快速 3D did not invoke POST /api/spatial/jobs")
	}
	if gotBody["quality_preset"] != "fast" {
		t.Fatalf("expected fast quality_preset after selecting 快速 3D, got %v", gotBody)
	}
}
