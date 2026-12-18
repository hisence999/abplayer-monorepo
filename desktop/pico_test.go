package main

import (
	"path/filepath"
	"testing"

	"ab-player-desktop/internal/config"
	"github.com/egoist/mygo"
)

func TestPicoEnvironment(t *testing.T) {
	oldBuild, oldProfile := picoTestBuild, config.DefaultOutputProfile
	oldName := mygo.App.Name()
	t.Cleanup(func() { mygo.App.SetName(oldName) })
	t.Cleanup(func() { picoTestBuild, config.DefaultOutputProfile = oldBuild, oldProfile })
	root := t.TempDir()
	t.Setenv("LOCALAPPDATA", root)
	t.Setenv("XDG_CACHE_HOME", root)
	t.Setenv("ABPLAYER_DATA_DIR", filepath.Join(root, "other-install"))
	t.Setenv("AVM_PORT", "8770")
	t.Setenv("SPATIAL_PORT", "8790")
	picoTestBuild = "1"
	if err := configureTestEnvironment(); err != nil {
		t.Fatal(err)
	}
	cfg, err := config.LoadDesktop(true)
	if err != nil || cfg.AvmPort != 18770 || cfg.SpatialPort != 18790 ||
		cfg.DataRoot != filepath.Join(root, "ABPlayer-PICO-Test") || !config.IsPicoTest() ||
		mygo.App.Name() != "ABPlayer Desktop PICO Test" {
		t.Fatal("test build did not isolate service ports, data and output profile", err)
	}
	other := cfg
	other.DataRoot, other.AvmDbPath = filepath.Join(root, "other-install"), filepath.Join(root, "other-install", "library.db")
	other.TargetDeviceSerial, other.OnboardingDone = "old", true
	other.AvmPort, other.SpatialPort = 8770, 8790
	if err := config.Save(other); err != nil {
		t.Fatal(err)
	}
	reloaded, err := config.LoadDesktop(true)
	if err != nil || reloaded.DesktopID == other.DesktopID || reloaded.OnboardingDone || reloaded.TargetDeviceSerial != "" ||
		reloaded.AvmDbPath != cfg.AvmDbPath || reloaded.AvmPort != 18770 || reloaded.SpatialPort != 18790 {
		t.Fatal("foreign settings leaked into test build", err)
	}
}
