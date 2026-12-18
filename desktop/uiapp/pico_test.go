package uiapp

import (
	"errors"
	"fmt"
	"net"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"sync/atomic"
	"testing"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/apk"
	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/service"
	"ab-player-desktop/internal/spatial"
	"ab-player-desktop/internal/syncpush"
)

func TestPicoBuildStaysOnLocalChannel(t *testing.T) {
	old := config.DefaultOutputProfile
	t.Cleanup(func() { config.DefaultOutputProfile = old })
	config.DefaultOutputProfile = "pico_space_pro"
	a := newPairingTestApp(t)
	var hits atomic.Int32
	a.apkUpdater.HTTP = &http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
		hits.Add(1)
		return nil, errors.New("unexpected PICO release check")
	})}
	a.tab = TabSync
	a.desktopVersionCode = 11
	a.releaseInfo = &apk.ReleaseInfo{APKAsset: &apk.ReleaseAsset{VersionCode: 12}, DesktopAsset: &apk.ReleaseAsset{VersionCode: 12}}
	a.picoAPK = &apk.LocalAPK{Path: "ABPlayer-PICO.apk", Adjacent: true}
	if a.selectedAPKLocked() != a.picoAPK {
		t.Fatal("disconnected test build did not default to PICO")
	}
	a.devices = []adb.Device{{Serial: "other", State: "device", Model: "Quest_3", AppCode: 11, Installed: true}}
	a.settings.TargetDeviceSerial = "other"
	a.settings.LastPairing = &config.PairedReceipt{Serial: "swan", Model: "PICO Space Pro", PushSpatial: true}
	if a.persistedPairingValidLocked() != nil || a.pairedModelLocked() == "PICO Space Pro" {
		t.Fatal("another headset was mistaken for the last paired PICO")
	}
	for _, model := range []string{"", "PICO Space Pro", "Quest_3"} {
		a.devices[0].Model = model
		a.settings.OnboardingDone = false
		a.onboard.step, a.onboard.serial = obInstall, "other"
		a.checkReleaseIfDue()
		a.CheckAPKRelease()
		a.CheckAPKReleaseManual()
		a.DownloadAndInstallReleaseAPK()
		a.autoInstallAPK()
		waitReleaseIdle(t, a)
		if hits.Load() != 0 || a.onboard.installTried || !a.lastReleaseAttempt.IsZero() || a.releaseLoading || a.apkBusy || a.desktopUpdateAvailableLocked() {
			t.Fatal("unexpected remote download in PICO build", model)
		}
	}
	a.settings.OnboardingDone = true
	if a.outputProfileLocked() != "quest" {
		t.Fatal("test channel must not change when Quest is connected")
	}
	texts := strings.Join(ui.NewTester(a.View(), 960, 650).Texts(), "\n")
	if strings.Contains(texts, "GH 更新") || !strings.Contains(texts, "Quest 本地包") {
		t.Fatal("online release control leaked into test build", texts)
	}
}

func TestPicoPortConflictAndRetry(t *testing.T) {
	old := config.DefaultOutputProfile
	t.Cleanup(func() { config.DefaultOutputProfile = old })
	config.DefaultOutputProfile = "pico_space_pro"
	a := newPairingTestApp(t)
	var hits atomic.Int32
	foreign := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		fmt.Fprint(w, `{"ok":true}`)
	}))
	defer foreign.Close()
	port := foreign.Listener.Addr().(*net.TCPAddr).Port
	a.settings.AvmPort, a.settings.SpatialPort = port, port
	a.settings.AvmDir, a.settings.SpatialDir = "", ""
	a.avmManager.Configure("", port)
	a.spatialManager.Configure(a.settings)
	a.spatialClient = spatial.NewClient(foreign.URL)
	a.refreshBindings(t.Context(), true)
	a.pollSpatialOnce()
	if hits.Load() != 0 || a.avmOnline || a.spatialOnline || a.avmInfo.AccessToken != "" ||
		a.avmManager.Ownership() != service.None || a.spatialManager.Ownership() != service.None {
		t.Fatal("PICO probed or adopted an unmanaged listener", hits.Load())
	}
	if err := a.stopService(service.External, port, nil); err == nil || !strings.Contains(err.Error(), "不能停止外部服务") {
		t.Fatal("external stop was not blocked", err)
	}
	checkBoth := func(conflict bool) {
		t.Helper()
		for _, err := range []error{a.avmManager.Start(a.settings), a.spatialManager.Start(a.settings, config.NewUUID())} {
			if err == nil || strings.Contains(err.Error(), "测试端口 "+strconv.Itoa(port)) != conflict {
				t.Fatalf("port conflict=%v, got %v", conflict, err)
			}
			if !conflict && !strings.Contains(err.Error(), "目录") {
				t.Fatalf("retry should reach directory validation, got %v", err)
			}
		}
	}
	checkBoth(true)
	foreign.Close()
	checkBoth(false)
	if hits.Load() != 0 {
		t.Fatal("foreign server was contacted", hits.Load())
	}
}

func TestPicoPairingAcrossUnplugRestartAndPlatformChange(t *testing.T) {
	old := config.DefaultOutputProfile
	t.Cleanup(func() { config.DefaultOutputProfile = old })
	config.DefaultOutputProfile = "pico_space_pro"
	a := newPairingTestApp(t)
	a.settings.TargetDeviceSerial = "same"
	a.settings.PushAvm, a.settings.PushSpatial, a.settings.PushBilibili = true, false, false
	a.devices = []adb.Device{
		{Serial: "same", State: "device", Model: "B3110", Hardware: "swan", Product: "swan", Brand: "Pico"},
		{Serial: "192.0.2.10:5555", State: "device", Model: "PICO Space Pro"},
	}
	sel := a.pairSelectionLocked()
	a.pairSelection, a.pushBusy, a.activeSessionID = &sel, true, "offline-fixture"
	a.finishPairing(a.activePairingGen, syncpush.AckResult{
		SessionID: a.activeSessionID, OK: true, Status: "applied", ProtocolVersion: config.ProtocolVersion,
	}, nil)
	a.saves.Wait()
	a.devices = a.devices[1:]
	a.invalidateChangedPairingLocked()
	if !a.pushDone || !a.wirelessReadyLocked() || a.pairedModelLocked() != "PICO Space Pro" {
		t.Fatal("USB unplug lost PICO pairing")
	}
	quest := adb.Device{Serial: "same", State: "device", Model: "Quest 3"}
	a.devices = []adb.Device{quest}
	if a.currentSelectionForLocked(sel) == sel || a.unplugPreservedLocked() {
		t.Fatal("another platform preserved the current sync")
	}
	a.Shutdown()
	b := NewApp()
	t.Cleanup(b.Shutdown)
	b.lanAddrs = a.lanAddrs
	if b.persistedPairingValidLocked() == nil || !b.wirelessReadyLocked() || b.pairedModelLocked() != "PICO Space Pro" {
		t.Fatal("normal shutdown lost saved PICO receipt")
	}
	b.devices = []adb.Device{quest}
	if b.persistedPairingValidLocked() != nil || b.outputProfileLocked() != "quest" || b.pairedModelLocked() == "PICO Space Pro" {
		t.Fatal("a matching USB serial must not transfer a receipt between platforms")
	}
}

func TestPicoQualityDisplay(t *testing.T) {
	a := newMockVisualApp()
	a.devices = []adb.Device{{Serial: "swan", State: "device", Model: "B3110", Product: "swan", Hardware: "swan", Brand: "Pico"}}
	a.settings.TargetDeviceSerial = "swan"
	a.tab = TabSpatial
	texts := strings.Join(ui.NewTester(a.View(), 960, 650).Texts(), "\n")
	if !strings.Contains(texts, "PICO Space Pro 实时转换会先测速") {
		t.Fatal("missing PICO throughput notice")
	}
	a.tab = TabCache
	a.queue = snapshotQueue([]spatial.Item{
		{ID: "probe", Title: "Probe", Status: "buffering", RenderProfile: "realtime", OutputProfile: "pico_space_pro"},
		{ID: "live", Title: "Live", Status: "ready_partial", Width: 5120, Height: 1440, RenderProfile: "realtime", OutputProfile: "pico_space_pro"},
	})
	texts = strings.Join(ui.NewTester(a.View(), 960, 650).Texts(), "\n")
	if !strings.Contains(texts, "PICO 正在测算实时分辨率") || !strings.Contains(texts, "PICO 实时 5120×1440") {
		t.Fatal("missing probe label or actual resolution", texts)
	}
}

func TestPicoSameVersionGuide(t *testing.T) {
	old := config.DefaultOutputProfile
	t.Cleanup(func() { config.DefaultOutputProfile = old })
	config.DefaultOutputProfile = "pico_space_pro"
	a := guideWithQuest(t)
	a.devices[0].Model = "PICO Space Pro"
	a.devices[0].AppVer = "1.2.1+12"
	a.devices[0].AppCode = 12
	a.onboard.step = obInstall
	a.picoAPK = &apk.LocalAPK{Path: "ABPlayer-PICO.apk", Name: "ABPlayer-PICO.apk", Adjacent: true}
	a.releaseInfo = &apk.ReleaseInfo{APKAsset: &apk.ReleaseAsset{VersionCode: 12}}
	page := func() onboardPage { return a.onboardPageFor(nil, Palette{}, a.onboardSnapshot()) }
	if !page().primaryOK || !strings.Contains(page().desc, "同版本覆盖") {
		t.Fatal("existing local PICO app should be usable")
	}
	a.onboard.manualAPK = true
	screen := ui.NewTester(a.View(), 960, 650)
	if page().primaryOK || !screen.HasText("安装同目录包") || screen.HasText("头显已是最新版本") {
		t.Fatal("same version must allow explicit replacement", screen.Texts())
	}
	a.apkLastResult = "签名不匹配"
	if page().primaryOK {
		t.Fatal("failed installation cannot confirm this step")
	}
	a.apkLastResult, a.apkVersionOnly, a.apkProgress = "仅核验包名和版本", true, 1
	if !page().primaryOK || !ui.NewTester(a.View(), 960, 650).HasText(a.apkLastResult) {
		t.Fatal("partial verification warning lost")
	}
}

func TestPicoDoesNotUseQuestReleases(t *testing.T) {
	a := &App{}
	a.devices = []adb.Device{{Serial: "swan", State: "device", Model: "PICO Space Pro", AppCode: 12, Installed: true}}
	a.localAPK = &apk.LocalAPK{Path: "ABPlayer-Release.apk", Adjacent: true}
	a.releaseInfo = &apk.ReleaseInfo{APKAsset: &apk.ReleaseAsset{VersionCode: 12}}
	a.onboard.step, a.onboard.serial = obInstall, "swan"
	if a.outputProfileLocked() != "pico_space_pro" {
		t.Fatal("wrong USB profile")
	}
	if a.selectedAPKLocked() != nil || apkCurrent(a.primaryDeviceLocked(), a.releaseInfo) {
		t.Fatal("PICO picked Quest package or version")
	}
	a.localAPK = nil
	a.releaseInfo.APKAsset.VersionCode++
	a.autoInstallAPK()
	if a.onboard.installTried || a.apkBusy {
		t.Fatal("started Quest release for PICO")
	}
	a.picoAPK = &apk.LocalAPK{Path: "ABPlayer-PICO.apk", Adjacent: true}
	if a.selectedAPKLocked() != a.picoAPK {
		t.Fatal("PICO sibling not selected")
	}
	a.devices[0].Model = "Quest 3"
	if a.selectedAPKLocked() != nil || a.outputProfileLocked() != "quest" {
		t.Fatal("Quest picked PICO package")
	}
	a.devices = nil
	a.settings.LastPairing = &config.PairedReceipt{Serial: "swan", Model: "PICO Space Pro"}
	if a.outputProfileLocked() != "pico_space_pro" {
		t.Fatal("lost PICO output after disconnect")
	}
	a.settings.TargetDeviceSerial = "other"
	if a.outputProfileLocked() != "quest" {
		t.Fatal("reused another device's output profile")
	}
}
