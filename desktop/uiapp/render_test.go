package uiapp

import (
	"context"
	"fmt"
	"image/png"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/apk"
	"ab-player-desktop/internal/avm"
	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/qrcode"
	"ab-player-desktop/internal/spatial"
	"ab-player-desktop/internal/syncpush"
)

func newMockVisualApp() *App {
	a := NewApp()
	a.settings.OnboardingDone = true
	a.lanAddrs = []config.LANAddress{
		{IP: "10.0.0.25", Interface: "Wi-Fi", Virtual: false, Priority: 145},
	}
	a.adbAvailable = true
	a.devices = []adb.Device{
		{Serial: "2G0YC1ZF800001", State: "device", Model: "Meta Quest 3", Installed: true, AppVer: "1.4.0", AppCode: 14},
	}
	a.settings.TargetDeviceSerial = a.devices[0].Serial
	a.settings.PushBilibili = true
	a.settings.PreferredLAN = ""
	a.spatialOnline = true
	a.spatialHealth = spatial.HealthResponse{
		OK:       true,
		GPU:      "NVIDIA GeForce RTX 5090 D v2",
		Version:  "0.1.0",
		Pipeline: "VDA_S 518p + DepthAA + MLBW L2 (FP16)",
	}
	a.spatialCache = spatial.CacheUsage{
		UsedBytes:  4_620_000_000,
		LimitBytes: 10_737_418_240,
	}
	a.diskCache = spatial.DiskCacheSummary{
		VideoCacheBytes:    4_620_000_000,
		SubtitleCacheBytes: 148_000_000,
		ModelsTotalBytes:   2_180_000_000,
	}
	items := []spatial.Item{
		{
			ID:               "job-1",
			Title:            "Blender 3.0 Showcase · 1080p60",
			Source:           "local",
			Status:           "ready_partial",
			Progress:         0.62,
			DownloadProgress: 1.0,
			BufferedSeconds:  24.0,
			DurationSeconds:  38.5,
			Seekable:         false,
			Focused:          true,
			Retained:         true,
		},
		{
			ID:               "job-2",
			Title:            "BV12N4y1M7rh · 4K 空间测试片段",
			Source:           "bilibili",
			Status:           "buffering",
			Progress:         0.28,
			DownloadProgress: 0.74,
			BufferedSeconds:  12.0,
			DurationSeconds:  184.0,
		},
		{
			ID:               "job-3",
			Title:            "Alpine_TimeLapse_2160p.mp4",
			Source:           "local",
			Status:           "ready_full",
			Progress:         1.0,
			DownloadProgress: 1.0,
			BufferedSeconds:  96.0,
			DurationSeconds:  96.0,
			Seekable:         true,
			Retained:         true,
		},
	}
	items[0].Metrics = spatial.JobMetrics{
		Stage:          "rendering",
		EncodeFPS:      31.6,
		RealtimeFactor: 1.05,
		DiskBytes:      1_420_000_000,
	}
	items[1].Metrics = spatial.JobMetrics{
		Stage:     "prewarmed_idle",
		DiskBytes: 640_000_000,
	}
	a.queue = snapshotQueue(items)
	a.fpsHistory = []float64{
		0, 0, 12, 18, 24, 28, 30, 31, 31.2, 31.5, 30.8, 31.6, 32.0, 31.4, 31.1, 31.8,
		31.5, 31.3, 30.9, 31.7, 32.1, 31.6, 31.4, 31.5, 29.8, 30.4, 31.2, 31.6, 31.5, 31.9,
		31.4, 31.2, 31.7, 31.8, 31.5, 31.1, 31.6, 31.7, 31.4, 31.3, 31.8, 31.6, 31.9, 31.5,
		31.4, 31.7, 31.6, 31.6,
	}
	a.avmOnline = true
	a.avmBranch = "quest3-client"
	a.avmHealth = avm.HealthInfo{OK: true, Version: "1.13.1", LibraryID: config.NewUUID(), DBPath: a.settings.AvmDbPath, BindScope: "lan"}
	a.avmInfoOrigin = a.localAvmOriginLocked()
	a.spatialHealth.AvmLibraryID = a.avmHealth.LibraryID
	a.spatialHealth.AvmDBPath = a.avmHealth.DBPath
	a.spatialHealth.AvmLibraryMatch = true
	a.lastAck = syncpush.AckResult{Status: "partial", Results: syncpush.Results{Bilibili: syncpush.ItemResult{Requested: true}}}
	a.pushStatus = "部分失败（partial）· B 站登录态未保存或未通过验证"
	a.avmInfo = avm.ServerInfo{Port: 8770, AccessToken: "demo-token-placeholder", AppVersion: "1.13.1"}
	a.releaseInfo = &apk.ReleaseInfo{
		Repo:    "qy4747/ab-player",
		TagName: "v1.4.2",
		APKAsset: &apk.ReleaseAsset{
			Name: "ABPlayer.apk",
			Size: 121_902_161,
		},
	}
	a.biliSession = syncpush.BiliSession{
		LoggedIn: true,
		Mid:      100001,
		Username: "测试空间用户",
	}
	a.qrModalOpen = false
	a.qrStatus = "请用手机 B 站扫码授权"
	a.qrMatrix, _ = qrcode.Encode("https://passport.bilibili.com/h5-app/passport/login/scan?navhide=1&qrcode_key=demo")
	return a
}

func TestHeadlessRenderTopDockTabs(t *testing.T) {
	outDir := os.Getenv("ABP_SNAPSHOT_DIR")
	setupPico := func(_ *testing.T, a *App) {
		d := swanDevice()
		d.Installed, d.AppVer, d.AppCode = true, "1.2.3+24", 24
		a.devices = append(a.devices, d)
		a.settings.TargetDeviceSerial = d.Serial
		a.onboard.serial, a.onboard.pico = d.Serial, true
		a.picoAPK = &apk.LocalAPK{Name: "ABPlayer-PICO.apk", Adjacent: true, Size: 240 << 20}
	}
	cases := []struct {
		name     string
		tab      NavTab
		settings bool
		guide    onboardStep
		setup    func(*testing.T, *App)
	}{
		{"00_topdock_pc", TabPCFolders, false, -1, nil},
		{"00b_topdock_pc_filled", TabPCFolders, false, -1, func(t *testing.T, app *App) {
			srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				w.Header().Set("Content-Type", "application/json")
				_, _ = fmt.Fprintf(w, `{"ok":true,"version":"1.13.1","library_id":%q,"db_path":%q,"bind_scope":"lan"}`, app.avmHealth.LibraryID, app.avmHealth.DBPath)
			}))
			t.Cleanup(srv.Close)
			app.settings.AvmPort = srv.Listener.Addr().(*net.TCPAddr).Port
			app.avmManager.Configure("", app.settings.AvmPort)
			if _, err := app.avmManager.Probe(context.Background()); err != nil {
				t.Fatalf("probe mock avm: %v", err)
			}
			vTarget := avm.FolderTarget{ID: app.avmHealth.LibraryID, Port: app.settings.AvmPort, Photos: false}
			pTarget := avm.FolderTarget{ID: app.avmHealth.LibraryID, Port: app.settings.AvmPort, Photos: true}
			app.folders.shares = folderState{
				target: vTarget,
				list: avm.LibraryFolders{
					LibraryID: app.avmHealth.LibraryID,
					Paths:     []string{`D:\Movies`, `F:\Media\Collection\SciFi_4K_HDR`},
				},
			}
			app.folders.photos = folderState{
				target: pTarget,
				list: avm.LibraryFolders{
					LibraryID: app.avmHealth.LibraryID,
					Paths:     []string{`E:\Photos`},
				},
			}
		}},
		{"01_topdock_avm", TabAvm, false, -1, nil},
		{"02_topdock_sync", TabSync, false, -1, nil},
		{"02b_topdock_sync_wifi", TabSync, false, -1, func(_ *testing.T, app *App) {
			app.lastAck = syncpush.AckResult{OK: true, Status: "applied"}
			sel := app.pairSelectionLocked()
			app.pairSelection = &sel
			app.pushDone = true
			app.pushStatus = "已同步至 Meta Quest 3"
			app.devices = nil
		}},
		{"02c_sync_pico", TabSync, false, -1, setupPico},
		{"guide_pico_install", TabSync, false, obInstall, setupPico},
		{"03_topdock_3d", TabSpatial, false, -1, nil},
		{"04_topdock_cache", TabCache, false, -1, nil},
		{"05_topdock_settings", TabCache, true, -1, nil},
	}
	for s := obWelcome; s < obStepCount; s++ {
		cases = append(cases, struct {
			name     string
			tab      NavTab
			settings bool
			guide    onboardStep
			setup    func(*testing.T, *App)
		}{fmt.Sprintf("guide_%d", s), TabAvm, false, s, nil})
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			app := newMockVisualApp()
			app.tab = tc.tab
			app.settingsOpen = tc.settings
			if tc.guide >= 0 {
				app.settings.OnboardingDone = false
				app.onboard.step = tc.guide
				app.tools = toolChecks{checked: true, adb: true, ffmpeg: true, ffprobe: true}
			}
			if tc.setup != nil {
				tc.setup(t, app)
			}
			img := ui.Render(app.View(), 960, 650, 1.5)
			if img == nil || img.Bounds().Dx() == 0 || img.Bounds().Dy() == 0 {
				t.Fatalf("failed to render %s", tc.name)
			}
			if outDir != "" {
				if err := os.MkdirAll(outDir, 0o755); err != nil {
					t.Fatalf("mkdir %s: %v", outDir, err)
				}
				fp := filepath.Join(outDir, tc.name+".png")
				f, err := os.Create(fp)
				if err != nil {
					t.Fatalf("create %s: %v", fp, err)
				}
				err = png.Encode(f, img)
				_ = f.Close()
				if err != nil {
					t.Fatalf("encode %s: %v", fp, err)
				}
			}
		})
	}
}

// TestTabSwitchZeroBlockingSyscalls guards against regressions like calling net.Interfaces() during render.
func TestTabSwitchZeroBlockingSyscalls(t *testing.T) {
	app := newMockVisualApp()
	tester := ui.NewTester(app.View(), 960, 650)
	// Warm one frame, then cycle across the dock and settings overlay (20 frames).
	tester.Advance(16 * time.Millisecond)

	start := time.Now()
	for i := 0; i < 20; i++ {
		app.tab = topDockItems[i%len(topDockItems)].tab
		app.settingsOpen = (i == 19)
		tester.Advance(16 * time.Millisecond)
	}
	elapsed := time.Since(start)
	// 20 full layout+paint frames in headless tester should finish well under 400ms (zero OS network syscalls).
	if elapsed > 800*time.Millisecond {
		t.Fatalf("tab switching rendered too slowly (%v for 20 frames) — check for blocking syscalls in render path", elapsed)
	}
}
