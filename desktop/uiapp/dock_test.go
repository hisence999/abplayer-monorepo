package uiapp

import (
	"slices"
	"testing"
	"time"

	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
)

func TestDockLayoutAndLocalInstall(t *testing.T) {
	a := newPairingTestApp(t)
	a.switchTab(TabPCFolders)
	a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "selected", State: "device"}}
	a.settings.TargetDeviceSerial = "selected"
	const install = "选择 APK 安装到当前头显"
	var screen *ui.Tester
	for _, width := range []int{960, 820} {
		screen = ui.NewTester(a.View(), width, 540)
		var right float32
		for _, label := range []string{"PC 文件夹", "AVM 片匣", "头显", "3D 转换", "缓存管理", install, "设置", "最小化", "最大化 / 还原", "关闭"} {
			button, ok := screen.AccessByRole(ui.RoleButton, label)
			r := button.Bounds
			if !ok || !button.Focusable || r.X < right || r.W < 28 || r.Y+r.H > 56 || r.X+r.W > float32(width) {
				t.Fatalf("dock at %d: %q missing, overlapping or clipped: %+v", width, label, r)
			}
			right = r.X + r.W
		}
	}
	picker := make(chan mygo.OpenDialogOptions, 1)
	a.openDialog = func(opts mygo.OpenDialogOptions) ([]string, error) {
		picker <- opts
		return nil, nil // cancel without touching a real headset
	}
	click(t, screen, install)
	select {
	case opts := <-picker:
		if opts.Directory || opts.Multiple || len(opts.Filters) != 1 || !slices.Equal(opts.Filters[0].Extensions, []string{"apk"}) {
			t.Fatal("expected the local APK picker", opts)
		}
	case <-time.After(time.Second):
		t.Fatal("install action did not open the picker")
	}
	settings, _ := screen.Access("设置")
	for _, state := range []string{"installing", "syncing", "disconnected"} {
		a.apkBusy, a.pushBusy = state == "installing", state == "syncing"
		if state == "disconnected" {
			a.devices = nil
		}
		screen.Frame()
		if _, ok := screen.Access(install); ok {
			t.Fatal("install available while", state)
		}
		if gear, ok := screen.Access("设置"); !ok || gear.Bounds != settings.Bounds {
			t.Fatal("settings moved while", state)
		}
	}
}

func TestFolderDockPendingSaveAndOfflineLibrary(t *testing.T) {
	a := newPairingTestApp(t)
	a.avmOnline = false
	a.switchTab(TabPCFolders)
	a.folders.shares.saving = true
	screen := ui.NewTester(a.View(), 820, 540)
	click(t, screen, "AVM 片匣")
	if a.tab != TabPCFolders || !screen.HasText("视频文件夹") {
		t.Fatal("changed folder target during a pending write")
	}
	a.folders.shares.saving = false
	click(t, screen, "AVM 片匣")
	open, ok := screen.AccessByRole(ui.RoleButton, "打开 AVM 片匣 Web")
	if a.tab != TabAvm || !ok || !open.Disabled || screen.HasText("扫描文件夹") {
		t.Fatal("offline AVM page", screen.Texts())
	}
	a.openURL = func(string) error { t.Fatal("opened offline AVM Web"); return nil }
	click(t, screen, "打开 AVM 片匣 Web")
	click(t, screen, "缓存管理")
	click(t, screen, "PC 文件夹")
	if a.tab != TabPCFolders || screen.HasText("打开 AVM 片匣 Web") || !screen.HasText("视频文件夹") || !screen.HasText("图片文件夹") {
		t.Fatal("indirect return to PC folders", screen.Texts())
	}
}
