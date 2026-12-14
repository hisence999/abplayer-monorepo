package uiapp

import (
	"strings"
	"testing"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/config"
)

func TestCloseToTrayPolicyAndTraySnapshot(t *testing.T) {
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = true
	a.settings.CloseToTray = true

	// Never hide when no native tray icon exists.
	if a.ShouldCloseToTray() {
		t.Fatal("must not close to tray without active tray icon")
	}

	a.SetTrayActive(true)
	if !a.ShouldCloseToTray() {
		t.Fatal("expected close-to-tray enabled once onboarded with active tray")
	}

	// Staging mode must never trap window in tray.
	a.settings.StagingID = config.NewUUID()
	if a.ShouldCloseToTray() {
		t.Fatal("staging mode must not close to tray")
	}
	a.settings.StagingID = ""

	// Onboarding without any running service allows direct close; once service runs, keeps it alive.
	a.settings.OnboardingDone = false
	a.avmOnline = false
	a.spatialOnline = false
	if a.ShouldCloseToTray() {
		t.Fatal("fresh onboarding with no services should close directly")
	}
	a.avmOnline = true
	if !a.ShouldCloseToTray() {
		t.Fatal("onboarding with running AVM should protect service by closing to tray")
	}
	a.settings.OnboardingDone = true

	// Snapshot reflects live services and Quest connection state.
	a.spatialOnline = true
	a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "usb-1", State: "device", Installed: true}}
	snap := a.TraySnapshot()
	if !snap.AvmRunning || !snap.SpatialRunning ||
		!strings.Contains(snap.AvmLine, "18770") ||
		!strings.Contains(snap.SpatialLine, "18790") ||
		!strings.Contains(snap.QuestLine, "Meta Quest 3") ||
		!strings.Contains(snap.ToolTip, "运行中") {
		t.Fatalf("unexpected wired tray snapshot: %+v", snap)
	}

	// Unplugged live LAN peer shows wireless status in tray.
	a.devices = nil
	a.avmHealth.LANPeerIP = "192.168.1.55"
	a.avmHealth.LANPeerActive = true
	a.avmHealth.LANPeerSeen = true
	snap = a.TraySnapshot()
	if !strings.Contains(snap.QuestLine, "192.168.1.55") {
		t.Fatalf("expected live LAN peer in tray snapshot, got %+v", snap)
	}

	// Settings UI toggles close-to-tray and exposes explicit full quit.
	quitCalled := false
	a.SetQuitHandler(func() { quitCalled = true })
	a.settingsOpen = true
	screen := ui.NewTester(a.View(), 960, 650)
	if !screen.HasText("关闭行为") || !screen.HasText("完全退出") {
		t.Fatalf("settings overlay missing close-to-tray or quit control: %v", screen.Texts())
	}
	click(t, screen, "关闭窗口时最小化到托盘")
	a.saves.Wait()
	if a.settings.CloseToTray || a.ShouldCloseToTray() {
		t.Fatal("toggling close-to-tray off in settings did not take effect")
	}
	click(t, screen, "完全退出")
	if !quitCalled {
		t.Fatal("clicking 完全退出 in settings did not invoke quit handler")
	}
}
