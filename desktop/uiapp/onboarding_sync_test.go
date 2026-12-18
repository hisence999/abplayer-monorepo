package uiapp

import (
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/apk"
	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/syncpush"
)

func guideWithQuest(t *testing.T) *App {
	t.Helper()
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = false
	a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "selected", State: "device", Installed: true, AppCode: 7}}
	a.settings.TargetDeviceSerial = a.devices[0].Serial
	a.onboard.serial = a.devices[0].Serial
	return a
}

func recordGuideSync(t *testing.T, a *App, spatial bool) {
	t.Helper()
	selection := a.pairSelectionLocked()
	a.pairSelection = &selection
	a.activeSessionID = "guide"
	ok := syncpush.ItemResult{Requested: true, Saved: true, Verified: true}
	results := syncpush.Results{Avm: ok}
	if spatial {
		results.Spatial = ok
	}
	a.finishPairing(a.activePairingGen, syncpush.AckResult{
		ProtocolVersion: 2, SessionID: "guide", Status: "applied", OK: true, Results: results,
	}, nil)
	a.saves.Wait()
	if !a.pushDone {
		t.Fatal("fixture must have a verified receipt")
	}
}

func TestGuideDefaultsAndReleaseSelection(t *testing.T) {
	a := guideWithQuest(t)
	if !a.onboard.skip3D || initialOnboarding(config.Settings{PushSpatial: true}).skip3D {
		t.Fatal("first run must opt in to CUDA, existing selection must survive")
	}
	welcome := ui.NewTester(a.View(), 820, 540)
	if !welcome.HasText("PC 文件夹") || welcome.HasText("AVM") {
		t.Fatal(welcome.Texts())
	}
	a.onboard.step = obInstall
	a.localAPK = &apk.LocalAPK{Path: "previous.apk", Name: "previous.apk"}
	a.autoInstallAPK()
	screen := ui.NewTester(a.View(), 820, 540)
	if a.apkBusy || a.onboard.installTried || screen.HasText("最新版本已安装") ||
		screen.HasText("头显已是最新版本") || !screen.HasText("选择安装包") {
		t.Fatal("no release must neither auto-install a remembered path nor claim latest", screen.Texts())
	}
	a.releaseInfo = &apk.ReleaseInfo{APKAsset: &apk.ReleaseAsset{VersionCode: 7}}
	if !apkCurrent(&a.devices[0], a.releaseInfo) {
		t.Fatal("verified current version not detected")
	}
	a.onboard.serial = "different"
	a.releaseInfo.APKAsset.VersionCode = 8
	a.autoInstallAPK()
	if a.apkBusy || a.onboard.installTried {
		t.Fatal("automatically targeted a different device")
	}
}

func TestGuideShowsAdjacentSiblingAPKOneClickInstall(t *testing.T) {
	a := guideWithQuest(t)
	a.devices[0].Installed = false
	a.onboard.step = obInstall
	a.releaseLoading = true // simulating slow/unreachable GitHub on a no-proxy PC
	a.localAPK = &apk.LocalAPK{Path: `D:\ABPlayer\ABPlayer-Release.apk`, Name: "ABPlayer-Release.apk", Size: 120 << 20, Adjacent: true}
	screen := ui.NewTester(a.View(), 820, 540)
	if !screen.HasText("已发现同目录安装包：ABPlayer-Release.apk") || !screen.HasText("安装同目录包") || !screen.HasText("选择安装包") {
		t.Fatalf("adjacent sibling APK should be offered immediately: %v", screen.Texts())
	}
	if a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("must not allow continuing before APK is installed")
	}
	a.devices[0].Installed = true
	a.apkProgress = 1
	if !a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("successful sibling APK install should allow continuing even while GitHub lookup is still pending")
	}
}

func TestGuidePrefersAdjacentAPKOverUnattendedGitHubDownload(t *testing.T) {
	a := guideWithQuest(t)
	a.devices[0].Installed = false
	a.onboard.step = obInstall
	a.localAPK = &apk.LocalAPK{Path: `D:\ABPlayer\ABPlayer-Release.apk`, Name: "ABPlayer-Release.apk", Size: 120 << 20, Adjacent: true}
	a.releaseInfo = &apk.ReleaseInfo{TagName: "v1.3.0", APKAsset: &apk.ReleaseAsset{Version: "1.3.0", VersionCode: 99, Name: "ABPlayer-Release.apk"}}
	a.autoInstallAPK()
	if a.apkBusy || a.onboard.installTried {
		t.Fatal("adjacent sibling APK must prevent unattended 30-minute GitHub download")
	}
	screen := ui.NewTester(a.View(), 820, 540)
	if !screen.HasText("已发现同目录安装包：ABPlayer-Release.apk") || !screen.HasText("安装同目录包") || !screen.HasText("在线下载") {
		t.Fatalf("expected offline sibling install plus optional online button: %v", screen.Texts())
	}
}

func TestWirelessIgnoredAndRerunOnboardingRecoversFromStaleUSBSerial(t *testing.T) {
	a := guideWithQuest(t)
	a.settings.OnboardingDone = true
	a.settings.TargetDeviceSerial = "2G0YC-OLD-USB"
	a.devices = []adb.Device{{Model: "Quest 3", Serial: "192.168.1.50:5555", State: "device", Wireless: true, Product: "eureka"}}
	if a.primaryDeviceLocked() != nil {
		t.Fatal("wireless ADB headset must never be selected")
	}
	a.settings.TargetDeviceSerial = ""
	if a.primaryDeviceLocked() != nil {
		t.Fatal("wireless ADB headset must remain ignored even with empty TargetDeviceSerial")
	}
	// Stale offline USB serial when re-running onboarding should unlock obHeadset cleanly for a wired USB Quest.
	a.devices = []adb.Device{{Model: "Quest 3", Serial: "2G0YC-NEW-USB", State: "device", Product: "eureka"}}
	a.settings.TargetDeviceSerial = "2G0YC-OLD-USB"
	a.restartOnboarding()
	a.saves.Wait()
	a.onboard.step = obHeadset
	if a.settings.TargetDeviceSerial != "" || a.primaryDeviceLocked() == nil || a.primaryDeviceLocked().Serial != "2G0YC-NEW-USB" {
		t.Fatalf("restartOnboarding kept offline TargetDeviceSerial %q", a.settings.TargetDeviceSerial)
	}
	// If a stale serial is still present while on obHeadset, a selector must be shown.
	a.settings.TargetDeviceSerial = "2G0YC-OLD-USB"
	screen := ui.NewTester(a.View(), 820, 540)
	if !screen.HasText("选择头显") {
		t.Fatalf("obHeadset should offer a headset selector when TargetDeviceSerial is stale: %v", screen.Texts())
	}
	// Sync page must not expose wireless QR or wireless ADB, must avoid false ADB alarms before first probe,
	// and must expose ADB repair once tools.checked confirms ADB is unavailable.
	a.settings.OnboardingDone = true
	a.tab = TabSync
	a.devices = nil
	a.adbAvailable = false
	a.tools.checked = false
	coldScreen := ui.NewTester(a.View(), 960, 650)
	if coldScreen.HasText("修复并检测 ADB") || !coldScreen.HasText("正在检测 ADB 与头显连接…") {
		t.Fatalf("sync page showed premature ADB warning before first probe: %v", coldScreen.Texts())
	}
	a.tools.checked = true
	syncScreen := ui.NewTester(a.View(), 960, 650)
	if syncScreen.HasText("生成无线配对码") || syncScreen.HasText("无线二维码") || syncScreen.HasText("无线 ADB") {
		t.Fatalf("wireless pairing/ADB controls leaked into sync page: %v", syncScreen.Texts())
	}
	if !syncScreen.HasText("修复并检测 ADB") {
		t.Fatalf("sync page missing ADB repair entry when ADB unavailable: %v", syncScreen.Texts())
	}
}

func TestRepairADBRecoveryAndFailure(t *testing.T) {
	waitRepair := func(a *App) {
		t.Helper()
		deadline := time.Now().Add(8 * time.Second)
		for time.Now().Before(deadline) {
			a.mu.Lock()
			busy := a.adbRepairBusy
			a.mu.Unlock()
			if !busy {
				return
			}
			time.Sleep(20 * time.Millisecond)
		}
		t.Fatal("RepairADB did not finish in time")
	}

	// Failure branch: missing ADB binary produces clear recovery guidance.
	a := newPairingTestApp(t)
	a.adbClient = adb.NewClient(filepath.Join(t.TempDir(), "missing-adb.exe"))
	a.RepairADB()
	waitRepair(a)
	a.mu.Lock()
	if a.adbAvailable || !a.tools.checked || !strings.Contains(a.adbRepairStatus, "仍未检测到可用 ADB") {
		t.Fatalf("unexpected failed RepairADB state: avail=%v checked=%v status=%q", a.adbAvailable, a.tools.checked, a.adbRepairStatus)
	}
	a.mu.Unlock()

	// Recovery branch + concurrent pollHardwareOnce race test.
	fakeADB := filepath.Join(t.TempDir(), "fake-adb.cmd")
	script := "@echo off\r\nif \"%1\"==\"version\" (\r\n  echo Android Debug Bridge version 1.0.41\r\n  exit /b 0\r\n)\r\nif \"%1\"==\"devices\" (\r\n  echo List of devices attached\r\n  echo 2G0YC-USB\tdevice model:Quest_3 product:eureka\r\n  exit /b 0\r\n)\r\nexit /b 1\r\n"
	if err := os.WriteFile(fakeADB, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	a.mu.Lock()
	a.adbClient = adb.NewClient(fakeADB)
	a.mu.Unlock()

	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		a.pollHardwareOnce()
	}()
	a.RepairADB()
	waitRepair(a)
	wg.Wait()

	a.mu.Lock()
	dev := a.primaryDeviceLocked()
	if !a.adbAvailable || !a.tools.adb || a.adbRepairStatus != "" || dev == nil || dev.Serial != "2G0YC-USB" {
		t.Fatalf("unexpected recovered RepairADB state: avail=%v tools=%+v status=%q dev=%+v", a.adbAvailable, a.tools, a.adbRepairStatus, dev)
	}
	a.mu.Unlock()
}

func TestLocalGuideInstallerNeverAutoDownloads(t *testing.T) {
	a := guideWithQuest(t)
	a.onboard.step = obHeadset
	a.apkProgress = 1 // a previous install must not validate this selection
	a.releaseInfo = &apk.ReleaseInfo{APKAsset: &apk.ReleaseAsset{VersionCode: 8}}
	screen := ui.NewTester(a.View(), 820, 540)
	click(t, screen, "本地安装")
	a.autoInstallAPK() // a late release lookup completed
	if !a.onboard.manualAPK || a.apkBusy || a.onboard.installTried || !screen.HasText("选择安装包") {
		t.Fatal("local selection must stay manual even if an online update is available", screen.Texts())
	}
	if !screen.HasText("等待选择安装包") || a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("a previously installed version cannot fulfill the local install step")
	}
	a.apkProgress = 1
	if !a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("installation succeeded but the user cannot continue")
	}
}

func TestGuideBackAndRestartInvalidateSync(t *testing.T) {
	a := guideWithQuest(t)
	a.onboard.step = obSync
	recordGuideSync(t, a, false)
	// An account added after the initial library-only approval must be sent
	// in a fresh session. Switching the target must stop that send.
	a.biliSession = syncpush.BiliSession{LoggedIn: true, Mid: 10, CookieHeader: "fixture"}
	a.goOnboard(obBili)
	a.saves.Wait()
	if a.pushDone || a.lastAck.SessionID != "" {
		t.Fatal("previous receipt survived Back")
	}
	a.devices[0].Serial, a.settings.TargetDeviceSerial = "different", "different"
	a.goOnboard(obSync)
	a.saves.Wait()
	if !a.settings.PushBilibili || a.pushDone || a.pushBusy || a.lastAck.SessionID != "" || a.pushStatus == "" {
		t.Fatal("reused approval or attempted an automatic send to a different device")
	}
	a.settings.OnboardingDone = true
	recordGuideSync(t, a, false)
	a.restartOnboarding()
	a.saves.Wait()
	if a.pushDone || a.pushStatus != "" || a.lastAck.SessionID != "" {
		t.Fatal("old receipt survived new guide")
	}
}

func TestGuideReceiptMatchesCurrentChoices(t *testing.T) {
	for label, change := range map[string]func(*App){
		"service identity": func(a *App) { a.avmHealth.LibraryID = config.NewUUID() },
		"device":           func(a *App) { a.devices = nil },
		"account":          func(a *App) { a.biliSession.Mid++ },
		"session":          func(a *App) { a.biliSession.CookieHeader = "different" },
		"selection":        func(a *App) { a.settings.PushAvm = false },
		"endpoint":         func(a *App) { a.manualSpatial = "http://other:18790" },
		"3D offline":       func(a *App) { a.spatialOnline = false },
	} {
		t.Run(label, func(t *testing.T) {
			a := guideWithQuest(t)
			a.settings.PushSpatial = true
			a.biliSession = syncpush.BiliSession{LoggedIn: true, Mid: 10, CookieHeader: "fixture"}
			recordGuideSync(t, a, true)
			change(a)
			if v := a.onboardSnapshot(); v.pushDone || v.ack.SessionID != "" {
				t.Fatal("stale receipt presented as verified")
			}
		})
	}
}

func TestGuideDeferred3DSync(t *testing.T) {
	a := guideWithQuest(t)
	a.onboard.step = obSync
	a.onboard.skip3D = false
	a.spatialOnline = false
	a.onboard.serial = "original" // no automatic pairing in this fixture
	a.startOnboardSync()
	a.saves.Wait()
	cfg, err := config.LoadDesktop(true)
	if err != nil || !cfg.SpatialSyncPending || cfg.PushSpatial || initialOnboarding(cfg).skip3D {
		t.Fatal("deferred 3D must remain selected after restart", err)
	}
	if p, err := a.checkedPayloadLocked(""); err != nil || p.AvmOrigin == "" || p.SpatialOrigin != "" {
		t.Fatal("library pairing blocked or included an offline 3D service", err)
	}
	recordGuideSync(t, a, false)
	a.saves.Wait()
	if !a.settings.SpatialSyncPending || !ui.NewTester(a.View(), 960, 650).HasText("PC 3D 转换待同步") {
		t.Fatal("initial success lost the pending conversion service")
	}
	a.settings.OnboardingDone = true
	a.tab = TabSync
	a.spatialOnline = true
	if !ui.NewTester(a.View(), 960, 650).HasText("补同步 PC 3D") || a.pushBusy {
		t.Fatal("service should offer a manual follow-up, not an automatic send")
	}
	a.settings.PushSpatial, a.settings.PushBilibili = true, true
	a.biliSession = syncpush.BiliSession{LoggedIn: true, CookieHeader: "fixture"}
	if p, err := a.checkedPayloadLocked("pending-spatial"); err != nil || p.AvmOrigin == "" ||
		p.AvmToken == "" || p.SpatialOrigin == "" || p.BilibiliCookie != "" {
		t.Fatal("follow-up should only send the two service connections", err)
	}
	a.spatialHealth.AvmLibraryMatch = false
	if _, err := a.checkedPayloadLocked("pending-spatial"); err == nil {
		t.Fatal("accepted an unrelated 3D service")
	}
	a.spatialHealth.AvmLibraryMatch = true
	recordGuideSync(t, a, true)
	a.saves.Wait()
	if cfg, err := config.LoadDesktop(true); err != nil || cfg.SpatialSyncPending || !cfg.PushSpatial {
		t.Fatal("missing confirmation of the actual 3D receipt", err)
	}
}

func TestOnboardingForbidsSkippingRequiredPairingAndHandlesSkipAvm(t *testing.T) {
	a := guideWithQuest(t)
	a.onboard.step = obSync
	a.onboard.skipLibrary = false
	a.onboard.skipAvm = true
	a.onboard.skip3D = true
	a.settings.PushAvm = true
	a.settings.PushBilibili = false
	a.settings.AvmEnabled = false

	screen := ui.NewTester(a.View(), 820, 540)
	if screen.HasText("稍后同步") {
		t.Fatal("obSync must not offer a skip-pairing bypass button", screen.Texts())
	}
	if a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()).primaryOK {
		t.Fatal("primary button must stay disabled before USB pairing completes")
	}
	// Payload for skipped AVM carries shared AVM origin/token + avm_enabled=false.
	p, err := a.checkedPayloadLocked("")
	if err != nil || p.AvmOrigin == "" || p.AvmToken == "" || p.AvmEnabled == nil || *p.AvmEnabled {
		t.Fatalf("skipped AVM onboarding must push avm_enabled=false: %+v %v", p, err)
	}

	var opened []string
	a.openURL = func(url string) error {
		opened = append(opened, url)
		return nil
	}
	recordGuideSync(t, a, false)
	screen.Frame()
	if !screen.HasText("配对已完成，可拔下数据线") {
		t.Fatal("post-pairing unplug hint missing", screen.Texts())
	}
	click(t, screen, "完成")
	a.saves.Wait()
	if !a.settings.OnboardingDone || a.settings.AvmEnabled || len(opened) != 0 {
		t.Fatalf("skipped AVM must finish onboarding directly without opening AVM Web: done=%v avm=%v opened=%v", a.settings.OnboardingDone, a.settings.AvmEnabled, opened)
	}
}

func TestOnboardingEnabledAvmReadyOpensWebSettingsOnly(t *testing.T) {
	a := guideWithQuest(t)
	a.onboard.step = obAvm
	a.onboard.skipLibrary = false
	a.onboard.skipAvm = false
	a.onboard.avmAgeConfirmed = true
	a.onboard.skip3D = true
	a.leaveOnboardAvm()
	a.saves.Wait()
	if !a.settings.AvmEnabled {
		t.Fatal("enabling AVM in onboarding must persist AvmEnabled=true")
	}
	a.onboard.step = obSync
	a.settings.PushAvm = true
	a.settings.PushBilibili = false
	p, err := a.checkedPayloadLocked("")
	if err != nil || p.AvmEnabled == nil || !*p.AvmEnabled {
		t.Fatalf("enabled AVM onboarding must push avm_enabled=true: %+v %v", p, err)
	}
	recordGuideSync(t, a, false)

	var opened []string
	a.openURL = func(url string) error {
		opened = append(opened, url)
		return nil
	}
	screen := ui.NewTester(a.View(), 820, 540)
	click(t, screen, "继续")
	if a.onboard.step != obReady {
		t.Fatal("enabled AVM must proceed to simplified obReady")
	}
	if !screen.HasText("去设置 AVM 文件夹位置") || !screen.HasText("完成") ||
		screen.HasText("戴上头显，打开 ABPlayer 即可开始观看") || screen.HasText("已连接并安装 ABPlayer") {
		t.Fatalf("obReady must be simplified with Web settings CTA and Finish only: %v", screen.Texts())
	}
	click(t, screen, "去设置 AVM 文件夹位置")
	if len(opened) != 1 || opened[0] != a.avmWebSettingsURL() || !strings.HasSuffix(opened[0], "/#/settings") {
		t.Fatalf("expected AVM Web settings URL, got %v", opened)
	}
	click(t, screen, "完成")
	a.saves.Wait()
	if !a.settings.OnboardingDone {
		t.Fatal("clicking 完成 did not finish onboarding")
	}
}

func TestOnboardingRerunRespectsExistingBilibiliSyncChoice(t *testing.T) {
	a := guideWithQuest(t)
	a.settings.OnboardingDone = true
	a.settings.PushBilibili = false
	a.biliSession = syncpush.BiliSession{LoggedIn: true, Mid: 42, Username: "已登录用户", CookieHeader: "SESSDATA=synthetic"}

	a.restartOnboarding()
	a.saves.Wait()
	if a.onboard.syncBili {
		t.Fatal("rerun onboarding must respect existing PushBilibili=false even when PC is logged in")
	}
	a.onboard.serial = a.devices[0].Serial
	a.onboard.step = obBili
	screen := ui.NewTester(a.View(), 820, 540)
	if !screen.HasText("已登录 B 站") || !screen.HasText("同步 B 站账号到头显") {
		t.Fatalf("obBili missing existing login status or explicit sync toggle: %v", screen.Texts())
	}
	a.onboard.serial = "no-auto-push"
	// Enter the sync step as the guide does. Its identity guard must run
	// before the test inspects the payload, without starting a background push.
	a.goOnboard(obSync)
	a.saves.Wait()
	if a.pushBusy {
		t.Fatal("mismatched guide target started pairing")
	}
	if a.settings.PushBilibili {
		t.Fatal("startOnboardSync must not re-enable PushBilibili automatically on rerun")
	}
	if p, err := a.checkedPayloadLocked(""); err != nil || p.BilibiliCookie != "" {
		t.Fatalf("bilibili cookie must not be pushed when user previously disabled sync: %+v %v", p, err)
	}

	// Respecting PushBilibili=true when already enabled.
	a.stopPairing()
	a.mu.Lock()
	a.settings.PushBilibili = true
	a.mu.Unlock()
	a.restartOnboarding()
	a.saves.Wait()
	if !a.onboard.syncBili {
		t.Fatal("rerun onboarding must preserve existing PushBilibili=true")
	}
}

func TestOnboardingSyncSurvivesUSBUnplugAndInvalidatesOnDeviceOrConfigChange(t *testing.T) {
	t.Run("skip AVM unplug allows clicking 完成", func(t *testing.T) {
		a := guideWithQuest(t)
		a.onboard.step = obSync
		a.onboard.skipLibrary = false
		a.onboard.skipAvm = true
		a.onboard.skip3D = true
		a.settings.PushAvm = true
		a.settings.PushBilibili = false
		a.settings.AvmEnabled = false
		recordGuideSync(t, a, false)

		// User follows the prompt and unplugs the USB cable on obSync.
		a.devices = nil
		screen := ui.NewTester(a.View(), 820, 540)
		if v := a.onboardSnapshot(); !v.pushDone || !a.onboardPageFor(nil, Palette{}, v).primaryOK {
			t.Fatalf("unplugging USB after verified obSync must keep primary action enabled: %+v", v)
		}
		click(t, screen, "完成")
		a.saves.Wait()
		if !a.settings.OnboardingDone {
			t.Fatal("clicking 完成 after USB unplug did not finish onboarding")
		}
	})

	t.Run("enabled AVM unplug allows clicking 继续 into obReady", func(t *testing.T) {
		a := guideWithQuest(t)
		a.onboard.step = obSync
		a.onboard.skipLibrary = false
		a.onboard.skipAvm = false
		a.onboard.skip3D = true
		a.settings.PushAvm = true
		a.settings.PushBilibili = false
		a.settings.AvmEnabled = true
		recordGuideSync(t, a, false)

		a.devices = nil
		screen := ui.NewTester(a.View(), 820, 540)
		click(t, screen, "继续")
		if a.onboard.step != obReady || !screen.HasText("去设置 AVM 文件夹位置") {
			t.Fatalf("unplugging USB after verified obSync blocked transition to obReady: step=%d texts=%v", a.onboard.step, screen.Texts())
		}
	})

	t.Run("plugging a different headset invalidates obSync receipt", func(t *testing.T) {
		a := guideWithQuest(t)
		a.onboard.step = obSync
		a.onboard.skipLibrary = false
		a.onboard.skipAvm = true
		a.settings.PushAvm = true
		a.settings.PushBilibili = false
		recordGuideSync(t, a, false)

		a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "other-usb", State: "device", Installed: true, AppCode: 7}}
		v := a.onboardSnapshot()
		if v.pushDone || a.onboardPageFor(nil, Palette{}, v).primaryOK {
			t.Fatalf("switching to a different USB headset must invalidate obSync receipt: %+v", v)
		}
	})

	t.Run("changing config while unplugged invalidates obSync receipt", func(t *testing.T) {
		a := guideWithQuest(t)
		a.onboard.step = obSync
		a.onboard.skipLibrary = false
		a.onboard.skipAvm = true
		a.settings.PushAvm = true
		a.settings.PushBilibili = false
		a.settings.AvmEnabled = false
		recordGuideSync(t, a, false)

		a.devices = nil
		a.settings.AvmEnabled = true
		v := a.onboardSnapshot()
		if v.pushDone || a.onboardPageFor(nil, Palette{}, v).primaryOK {
			t.Fatalf("changing AvmEnabled while unplugged must invalidate obSync receipt: %+v", v)
		}
	})
}

func TestPendingSpatialReadyAutoPopupAndBanner(t *testing.T) {
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = true
	a.settings.SpatialSyncPending = true
	a.settings.PushAvm = true
	a.settings.PushSpatial = false
	a.tab = TabPCFolders
	a.avmOnline = true
	a.spatialOnline = false

	screen := ui.NewTester(a.View(), 960, 650)
	if screen.HasText("PC 3D 转换已就绪") {
		t.Fatalf("must not prompt before spatial service is ready: %v", screen.Texts())
	}

	// Once Spatial comes online with matching library, the prompt opens automatically once.
	a.spatialOnline = true
	a.spatialHealth.AvmLibraryID = a.avmHealth.LibraryID
	a.spatialHealth.AvmLibraryMatch = true
	a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "usb-1", State: "device", Installed: true}}
	a.settings.TargetDeviceSerial = "usb-1"
	screen.Frame()
	if !a.pendingSpatialModal || !screen.HasText("PC 3D 转换已就绪") || !screen.HasText("一键同步 PC 3D") {
		t.Fatalf("ready pending spatial must auto-open prompt with one-click sync CTA: modal=%v texts=%v", a.pendingSpatialModal, screen.Texts())
	}

	// Dismissing the popup does not re-open it, while the highlighted top banner remains visible.
	click(t, screen, "稍后同步")
	screen.Frame()
	if a.pendingSpatialModal || !screen.HasText("PC 3D 转换已就绪，待同步到头显") || !screen.HasText("一键同步 PC 3D") {
		t.Fatalf("dismissed popup must stay closed while highlighted banner remains: modal=%v texts=%v", a.pendingSpatialModal, screen.Texts())
	}
}
