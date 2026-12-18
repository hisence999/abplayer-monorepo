//go:build quest_device

// Opt-in Tier 2. Never invoked by offline tests. Uses the same device
// selection, installer, pairing controller and status display as the desktop.
package uiapp

import (
	"context"
	"fmt"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/syncpush"
)

func questController(t *testing.T) *App {
	t.Helper()
	serial := os.Getenv("ABPLAYER_QUEST_SERIAL")
	if serial == "" || !filepath.IsAbs(os.Getenv("ABPLAYER_DATA_DIR")) || os.Getenv("AVM_PORT") != "18770" || os.Getenv("SPATIAL_PORT") != "18790" {
		t.Fatal("select a Quest serial and configure an isolated development data directory and ports")
	}
	a := NewApp()
	a.settings.PreferredLAN = os.Getenv("ABPLAYER_QUEST_LAN")
	t.Cleanup(a.Shutdown)
	a.settings.TargetDeviceSerial = serial
	a.devices, _ = a.adbClient.Devices(context.Background(), config.DefaultAppID)
	if d := a.primaryDeviceLocked(); d == nil || !d.OnlineQuest() {
		t.Fatal("selected Quest unavailable")
	}
	return a
}

func TestQuestInstall(t *testing.T) {
	a := questController(t)
	d := a.primaryDeviceLocked()
	old := d.AppCode
	path := os.Getenv("ABPLAYER_QUEST_APK")
	if !filepath.IsAbs(path) {
		t.Fatal("ABPLAYER_QUEST_APK must be an absolute path")
	}
	t.Logf("before %s versionName=%s code=%d", config.DefaultAppID, d.AppVer, old)
	a.installAPKToSerial(context.Background(), d.Serial, path, 0)
	if a.apkProgress != 1 {
		t.Fatal(a.apkLastResult)
	}
	devs, err := a.adbClient.Devices(context.Background(), config.DefaultAppID)
	if err != nil {
		t.Fatal(err)
	}
	got := adb.SelectHeadset(devs, d.Serial)
	if got == nil || !got.Installed || got.AppCode <= old {
		t.Fatalf("version did not increase: %s", a.apkLastResult)
	}
	t.Logf("after %s versionName=%s code=%d", config.DefaultAppID, got.AppVer, got.AppCode)
}

func waitFor(t *testing.T, what string, limit time.Duration, condition func() bool) {
	t.Helper()
	for until := time.Now().Add(limit); time.Now().Before(until); time.Sleep(200 * time.Millisecond) {
		if condition() {
			return
		}
	}
	t.Fatalf("timeout: %s", what)
}

func TestQuestPairing(t *testing.T) {
	a := questController(t)
	serial := a.settings.TargetDeviceSerial
	ctx := context.Background()
	if !a.validLANLocked() || a.activeLANIPLocked() != os.Getenv("ABPLAYER_QUEST_LAN") {
		t.Fatal("specify a physical LAN interface")
	}
	if !strings.HasPrefix(filepath.Base(a.settings.DataRoot), "wave1-device-") || !strings.EqualFold(a.settings.AvmDbPath, config.AvmDB()) {
		t.Fatal("use an isolated wave1-device-* fixture")
	}
	for _, port := range []int{18770, 18790} {
		ln, err := net.Listen("tcp", fmt.Sprintf(":%d", port))
		if err != nil {
			t.Fatal("isolated port busy", err)
		}
		ln.Close()
	}
	t.Cleanup(func() {
		if t.Failed() {
			t.Log("managed AVM", a.avmManager.Logs())
			t.Log("managed Spatial", a.spatialManager.Logs())
		}
	})
	if err := a.avmManager.Start(a.settings); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "AVM", 25*time.Second, func() bool {
		h, e := a.avmManager.Probe(ctx)
		return e == nil && matchesLibrary(a.settings, h)
	})
	h, _ := a.avmManager.Probe(ctx)
	if err := a.spatialManager.Start(a.settings, h.LibraryID); err != nil {
		t.Fatal(err)
	}
	waitFor(t, "Spatial", 40*time.Second, func() bool {
		a.refreshBindings(ctx, false)
		return a.sameLibraryLocked() && a.resolvedAvmTokenLocked() != ""
	})
	t.Log("managed library identity, LAN bind and token source verified")
	if err := a.spatialClient.ClearAuth(ctx); err != nil {
		t.Fatal(err)
	}
	if !a.avmInfo.RequireTokenRemote {
		t.Fatal("Keystore verification requires an authenticated AVM library")
	}
	run := func(args ...string) string {
		t.Helper()
		cmd := exec.Command("adb", append([]string{"-s", serial}, args...)...)
		out, err := cmd.Output()
		if err != nil {
			t.Fatalf("adb %s failed: %v", args[0], err)
		}
		return strings.TrimSpace(string(out))
	}
	a.settings.PushAvm = true
	a.settings.PushSpatial = true
	a.settings.PushBilibili = true
	a.settings.DesktopID = config.NewUUID()
	a.biliSession = syncpush.BiliSession{LoggedIn: true, CookieHeader: "invalid=synthetic"}
	check := func(expected string, retry bool) syncpush.AckResult {
		t.Helper()
		if retry {
			a.retryPairing("bilibili")
		} else {
			a.PushConfigToQuest()
		}
		waitFor(t, "ack "+expected, 35*time.Second, func() bool { a.mu.Lock(); defer a.mu.Unlock(); return !a.pushBusy })
		a.mu.Lock()
		ack, msg, green := a.lastAck, a.pushStatus, a.pushDone
		a.mu.Unlock()
		t.Logf("retry=%v status=%s green=%v UI=%s", retry, ack.Status, green, msg)
		if ack.Status != expected || green != (expected == "applied") || ack.OK != green || ack.ProtocolVersion != 2 || ack.SessionID == "" {
			t.Fatal("unexpected receipt")
		}
		return ack
	}
	partial := check("partial", false)
	if !partial.Results.Avm.Requested || !partial.Results.Spatial.Requested || partial.Results.Avm.Failed() || partial.Results.Spatial.Failed() || !partial.Results.Bilibili.Failed() {
		t.Fatal("expected only failed cookie")
	}
	single := check("partial", true)
	if single.Results.Avm.Requested || single.Results.Spatial.Requested || !single.Results.Bilibili.Failed() {
		t.Fatal("not a single item retry")
	}
	a.mu.Lock()
	a.settings.PushBilibili = false
	a.mu.Unlock()
	check("applied", false)
	run("shell", "am", "force-stop", config.DefaultAppID)
	a.mu.Lock()
	p := a.buildPushPayloadLocked()
	a.mu.Unlock()
	p.AvmToken, p.SpatialOrigin = "", ""
	s, err := syncpush.StartPairing("127.0.0.1", "127.0.0.1", p, 30*time.Second)
	if err != nil {
		t.Fatal(err)
	}
	ack, err := s.PushViaADB(ctx, a.adbClient, serial, config.DefaultAppID, false)
	if err != nil || !ack.OK || !ack.Results.Avm.Verified {
		t.Fatalf("Keystore recovery failed: %s %v", ack.Status, err)
	}
	t.Log("cold start verified AVM using saved key, no token delivered")
}
