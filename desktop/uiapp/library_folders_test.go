package uiapp

import (
	"context"
	"encoding/json"
	"net"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"slices"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/avm"
	"ab-player-desktop/internal/config"
)

func waitForFolders(t *testing.T, a *App) folderState {
	t.Helper()
	for until := time.Now().Add(3 * time.Second); time.Now().Before(until); {
		a.mu.Lock()
		f := a.folders.shares
		photosBusy := a.folders.photos.loading || a.folders.photos.saving
		a.mu.Unlock()
		if !f.loading && !f.saving && !photosBusy {
			return f
		}
		time.Sleep(5 * time.Millisecond)
	}
	t.Fatal("folder request did not finish")
	return folderState{}
}

func TestPCFoldersSeparateFromAvmWebManagement(t *testing.T) {
	a := newPairingTestApp(t)
	a.tab = TabPCFolders
	a.settings.LibraryFolder = `D:\LegacyChoice`
	id := a.avmHealth.LibraryID
	pc := avm.LibraryFolders{LibraryID: id, Paths: []string{`D:\Family`}}
	photos := avm.LibraryFolders{LibraryID: id, Paths: []string{`D:\Albums`}}
	var mu sync.Mutex
	var stats atomic.Int32
	conflict := true
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		var list *avm.LibraryFolders
		switch r.URL.Path {
		case "/api/health":
			_ = json.NewEncoder(w).Encode(a.avmHealth)
			return
		case "/api/stats":
			stats.Add(1)
			_, _ = w.Write([]byte(`{"movies":123}`))
			return
		case "/api/desktop/folders":
			list = &pc
		case "/api/desktop/photo-folders":
			list = &photos
		default:
			t.Errorf("unexpected request %s (AVM catalog folders must not be fetched by desktop UI)", r.URL.Path)
			http.NotFound(w, r)
			return
		}
		if r.Method == http.MethodPut {
			var change avm.FolderUpdate
			if err := json.NewDecoder(r.Body).Decode(&change); err != nil || change.LibraryID != id || !slices.Equal(change.Previous, list.Paths) || change.Paths == nil {
				t.Errorf("bad folder precondition %+v %v", change, err)
				w.WriteHeader(400)
				return
			}
			if change.Rescan || change.MinSizeMB != nil || change.AutoScrape != nil || change.ScrapeNow {
				t.Errorf("PC shares must not trigger scan or scrape: %+v", change)
			}
			if list == &pc && conflict {
				conflict = false
				pc.Paths = append(pc.Paths, `F:\Other`)
				w.WriteHeader(409)
				return
			}
			list.Paths = change.Paths
		}
		_ = json.NewEncoder(w).Encode(list)
	}))
	defer srv.Close()
	a.settings.AvmPort = srv.Listener.Addr().(*net.TCPAddr).Port
	a.avmManager.Configure("", a.settings.AvmPort)
	if _, err := a.avmManager.Probe(context.Background()); err != nil {
		t.Fatal(err)
	}
	a.refreshLibraryFolders(true)
	f := waitForFolders(t, a)
	tester := ui.NewTester(a.View(), 960, 650)
	if !tester.HasText("视频文件夹") || !tester.HasText(`D:\Family`) || !tester.HasText("图片文件夹") || !tester.HasText(`D:\Albums`) ||
		!tester.HasText("取消共享") || tester.HasText("移除") || tester.HasText("重新扫描") || tester.HasText("LegacyChoice") || stats.Load() != 0 {
		t.Fatal("PC folders page missing clear video/photo split or leaked AVM controls", tester.Texts())
	}
	a.requestFolders(a.folders.photos.target, &folderChange{add: []string{`D:\Summer`}})
	f = waitForFolders(t, a)
	if !slices.Equal(a.folders.photos.list.Paths, []string{`D:\Albums`, `D:\Summer`}) || !slices.Equal(f.list.Paths, []string{`D:\Family`}) {
		t.Fatal("photo share crossed into video settings")
	}
	// Overlapping path with AVM directories is allowed with zero restriction.
	a.requestFolders(f.target, &folderChange{add: []string{`d:\family\`, `E:\AVMOverlap`, `H:\Films`}})
	f = waitForFolders(t, a)
	if f.err == "" || f.retry == nil {
		t.Fatal("concurrent edit did not surface a retry")
	}
	tester.Frame()
	click(t, tester, "重试")
	f = waitForFolders(t, a)
	if f.err != "" || !slices.Equal(f.list.Paths, []string{`D:\Family`, `F:\Other`, `E:\AVMOverlap`, `H:\Films`}) {
		t.Fatalf("multiple folders, de-duplication or concurrent edit lost %+v", f)
	}
	a.requestFolders(f.target, &folderChange{remove: `e:\avmoverlap`})
	f = waitForFolders(t, a)
	if f.err != "" || !slices.Equal(f.list.Paths, []string{`D:\Family`, `F:\Other`, `H:\Films`}) {
		t.Fatal(f)
	}
	// Removing all video folders shows explicit empty state.
	for _, p := range []string{`D:\Family`, `F:\Other`, `H:\Films`} {
		a.requestFolders(f.target, &folderChange{remove: p})
		f = waitForFolders(t, a)
	}
	tester.Frame()
	if !tester.HasText("暂未添加视频文件夹") {
		t.Fatal("empty video folder list missing clear empty state", tester.Texts())
	}
	// Switching to AVM 片匣 shows simplified page without desktop folder/scan/scrape management.
	click(t, tester, "AVM 片匣")
	tester.Frame()
	if a.tab != TabAvm || !tester.HasText("打开 AVM 片匣 Web") || !tester.HasText("开启并同步到头显") ||
		tester.HasText("扫描文件夹") || tester.HasText("重新扫描") || tester.HasText("包含小视频") ||
		tester.HasText("扫描后自动刮削") || tester.HasText("立即补刮") || tester.HasText("LegacyChoice") {
		t.Fatal("AVM 片匣 page not simplified to status/sync/Web shortcuts", tester.Texts())
	}
	for deadline := time.Now().Add(time.Second); !tester.HasText("123 部影片") && time.Now().Before(deadline); {
		time.Sleep(5 * time.Millisecond)
		tester.Frame()
	}
	if stats.Load() != 1 || !tester.HasText("123 部影片") {
		t.Fatal("missing AVM statistics", tester.Texts())
	}
	var opened []string
	a.openURL = func(url string) error {
		opened = append(opened, url)
		return nil
	}
	click(t, tester, "打开 AVM 片匣 Web")
	click(t, tester, "设置 AVM 文件夹位置")
	if !slices.Equal(opened, []string{srv.URL, srv.URL + "/#/settings"}) {
		t.Fatal("AVM Web shortcuts opened unexpected URLs", opened)
	}

	// Onboarding obLibrary shows both video & photo folders and allows empty directories.
	a.settings.OnboardingDone = false
	a.onboard.step = obLibrary
	a.refreshLibraryFolders(true)
	waitForFolders(t, a)
	tester.Frame()
	if !tester.HasText("视频文件夹") || !tester.HasText("图片文件夹") || !tester.HasText("暂未添加视频文件夹") ||
		tester.HasText("仅本机访问") || tester.HasText("局域网访问") {
		t.Fatal("obLibrary must show video+photo folders with empty state and no local-only check", tester.Texts())
	}
	if !a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("obLibrary must allow continuing with empty video folders")
	}

	// Onboarding obAvm requires explicit 18+ confirmation before enabling and omits folder/scrape UI.
	a.goOnboard(obAvm)
	tester.Frame()
	if !tester.HasText("跳过 AVM 片匣") || !tester.HasText("AVM 片匣（R18 成人影片 · 可选）") ||
		tester.HasText("扫描文件夹") || tester.HasText("扫描后自动刮削") {
		t.Fatal("obAvm must default to skipped with explicit R18 wording and omit folder/scrape UI", tester.Texts())
	}
	a.setOnboardSkipAvm(false)
	tester.Frame()
	if !tester.HasText("我已满 18 周岁，确认开启成人影片管理功能（AVM 片匣）") ||
		a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("obAvm opt-in must require 18+ confirmation before continuing", tester.Texts())
	}
	a.setOnboardAvmAgeConfirmed(true)
	tester.Frame()
	if !tester.HasText("将在头显启用 AVM 片匣") || !a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK ||
		tester.HasText("扫描文件夹") || tester.HasText("扫描后自动刮削") || tester.HasText("重新扫描") {
		t.Fatal("obAvm confirmed opt-in must unlock continue and delegate folder setup to Web without desktop scan/scrape UI", tester.Texts())
	}
}

func TestAvmPageReEnableEntryPersistsAndRequestsSync(t *testing.T) {
	a := newPairingTestApp(t)
	a.tab = TabAvm
	a.settings.AvmEnabled = false
	a.avmAgeConfirmed = false
	a.settings.PushAvm = false
	a.settings.LibraryDisabled = true
	screen := ui.NewTester(a.View(), 960, 650)
	if !screen.HasText("头显端未开启 AVM 片匣") || !screen.HasText("R18 成人影片") ||
		!screen.HasText("我已满 18 周岁，确认开启成人影片管理功能（AVM 片匣）") || !screen.HasText("开启并同步到头显") {
		t.Fatalf("missing disabled AVM R18 state, 18+ gate, or re-enable CTA: %v", screen.Texts())
	}
	// Clicking enable before 18+ confirmation must not enable AVM.
	a.EnableAndSyncAvm()
	if a.settings.AvmEnabled {
		t.Fatal("EnableAndSyncAvm must refuse enabling before 18+ confirmation")
	}
	click(t, screen, "我已满 18 周岁，确认开启成人影片管理功能（AVM 片匣）")
	click(t, screen, "开启并同步到头显")
	a.saves.Wait()
	stored, err := config.Load()
	if err != nil || !stored.AvmEnabled || !stored.PushAvm || stored.LibraryDisabled {
		t.Fatalf("EnableAndSyncAvm did not persist enabled state: stored=%+v err=%v", stored, err)
	}
	if p, err := a.checkedPayloadLocked("avm-sync"); err != nil || p.AvmEnabled == nil || !*p.AvmEnabled || p.AvmOrigin == "" || p.AvmToken == "" {
		t.Fatalf("re-enabled AVM payload must carry avm_enabled=true and shared token: %+v %v", p, err)
	}
	// Turning AVM switch OFF on TabAvm with a wired headset connected also offers direct sync of avm_enabled=false.
	a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "usb-1", State: "device", Installed: true}}
	a.settings.TargetDeviceSerial = "usb-1"
	screen.Frame()
	click(t, screen, "头显显示 AVM 片匣")
	a.saves.Wait()
	if a.settings.AvmEnabled || !screen.HasText("同步关闭状态") || !screen.HasText("开启并同步到头显") {
		t.Fatalf("toggling AVM off on TabAvm should expose direct off-sync action: enabled=%v texts=%v", a.settings.AvmEnabled, screen.Texts())
	}
	if p, err := a.checkedPayloadLocked("avm-sync"); err != nil || p.AvmEnabled == nil || *p.AvmEnabled || p.AvmOrigin == "" || p.AvmToken == "" {
		t.Fatalf("off-sync payload must carry avm_enabled=false and shared token: %+v %v", p, err)
	}
}

func TestFolderUpdatesRejectChangedIdentityAndReadOnly(t *testing.T) {
	a := newPairingTestApp(t)
	a.tab = TabPCFolders
	var writes atomic.Int32
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodGet {
			writes.Add(1)
		}
		if r.URL.Path == "/api/health" {
			_ = json.NewEncoder(w).Encode(a.avmHealth)
			return
		}
		_ = json.NewEncoder(w).Encode(avm.LibraryFolders{LibraryID: config.NewUUID(), Paths: []string{`C:\AnotherLibrary`}})
	}))
	defer srv.Close()
	a.settings.AvmPort = srv.Listener.Addr().(*net.TCPAddr).Port
	a.avmManager.Configure("", a.settings.AvmPort)
	if _, err := a.avmManager.Probe(context.Background()); err != nil {
		t.Fatal(err)
	}
	target := a.folderTargetLocked()
	edit := &folderChange{add: []string{filepath.Join(t.TempDir(), "new")}}
	a.requestFolders(target, edit)
	f := waitForFolders(t, a)
	if f.err == "" || f.list.Paths != nil || writes.Load() != 0 {
		t.Fatalf("wrong library request %+v", f)
	}
	a.settings.StagingID = a.avmHealth.LibraryID
	a.avmHealth.BindScope = "loopback"
	if target := a.folderTargetLocked(); target.ID != "" {
		t.Fatal("staging permits folder updates")
	}
	a.requestFolders(target, edit)
	if f := waitForFolders(t, a); f.saving || writes.Load() != 0 {
		t.Fatal("staging wrote folders")
	}
}

func TestFolderRemovalLeavesEmptyArray(t *testing.T) {
	f := avm.LibraryFolders{Paths: []string{`C:\Only`}}
	if c := (folderChange{add: []string{`c:\Only\.`}}).apply(f); c != nil {
		t.Fatal("duplicate submitted")
	}
	if c := (folderChange{remove: `C:\Only`}).apply(f); c == nil || c.Paths == nil || len(c.Paths) != 0 || len(c.Previous) != 1 {
		t.Fatal("last removal must use []", c)
	}
}
