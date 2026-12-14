//go:build windows && embed_bundle

package adb

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

func TestPackagedADBWithoutPlatformTools(t *testing.T) {
	root := t.TempDir()
	t.Setenv("ABPLAYER_DATA_DIR", root)
	t.Setenv("PATH", "")
	if err := InstallBundled(); err != nil {
		t.Fatal(err)
	}
	client := NewClient("")
	bin := client.bin()
	if !filepath.IsAbs(bin) || filepath.Dir(filepath.Dir(bin)) != filepath.Join(root, "runtime") ||
		!client.Available(context.Background()) {
		t.Fatalf("bundled adb unavailable at %q", bin)
	}
	if NewClient("override.exe").bin() != "override.exe" {
		t.Fatal("ignored custom adb path")
	}
	dir := filepath.Dir(bin)
	for _, name := range []string{"AdbWinApi.dll", "AdbWinUsbApi.dll", "NOTICE.txt"} {
		info, err := os.Stat(filepath.Join(dir, name))
		if err != nil || info.Size() == 0 {
			t.Fatalf("missing or empty %s", name)
		}
	}
	if err := os.WriteFile(filepath.Join(dir, "AdbWinApi.dll"), []byte("corrupt"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := InstallBundled(); err != nil || !client.Available(context.Background()) {
		t.Fatalf("repair failed: %v", err)
	}
}
