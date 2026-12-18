package bootstrap

import (
	"context"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"testing"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/embedded"
)

func TestAVMRepairIgnoresInstallerOverrides(t *testing.T) {
	t.Setenv("UV_TARGET", "unrelated")
	t.Setenv("UV_FIND_LINKS", "unrelated")
	t.Setenv("UV_LINK_MODE", "hardlink")
	env := avmRepairEnv()
	if slices.Contains(env, "UV_TARGET=unrelated") || slices.Contains(env, "UV_FIND_LINKS=unrelated") ||
		slices.Contains(env, "UV_LINK_MODE=hardlink") || !slices.Contains(env, "UV_LINK_MODE=copy") {
		t.Fatal("repair inherited installer overrides")
	}
}

func TestRebuildAVMRollback(t *testing.T) {
	for _, mode := range []string{"before-create", "install", "cancel", "already-canceled"} {
		t.Run(mode, func(t *testing.T) {
			root := t.TempDir()
			t.Setenv("ABPLAYER_DATA_DIR", root)
			venv := config.VenvDir("avm")
			if err := os.MkdirAll(venv, 0700); err != nil {
				t.Fatal(err)
			}
			if err := writeStamp(venv, "original"); err != nil {
				t.Fatal(err)
			}
			work := t.TempDir()
			ctx, cancel := context.WithCancel(t.Context())
			defer cancel()
			want := errors.New("failed")
			if mode == "already-canceled" {
				cancel()
			}
			if strings.Contains(mode, "cancel") {
				want = context.Canceled
			}
			err := rebuildAVM(ctx, venv, work, func() error {
				if mode == "already-canceled" {
					t.Fatal("started after cancellation")
				}
				if mode == "before-create" {
					return want
				}
				if err := os.Mkdir(venv, 0700); err != nil {
					return err
				}
				if mode == "cancel" {
					cancel()
					return nil
				}
				return want
			})
			if !errors.Is(err, want) || readStamp(venv) != "original" {
				t.Fatalf("expected rollback after %s, got %v", mode, err)
			}
		})
	}
}

func TestAVMOfflineRepair(t *testing.T) {
	if runtime.GOOS != "windows" || runtime.GOARCH != "amd64" || !embedded.HasAvmWheels() {
		t.Skip("requires the Windows x64 release bundle")
	}
	root := t.TempDir()
	t.Setenv("ABPLAYER_DATA_DIR", root)
	t.Setenv("UV_OFFLINE", "1")
	t.Setenv("UV_NO_CONFIG", "1")
	dir := filepath.Join(root, "services", "avm")
	if _, err := embedded.ExtractService(embedded.AvmZip, dir); err != nil {
		t.Fatal(err)
	}
	r := NewRuntimeManager(nil)
	r.autoProbed = true
	r.runCmd = func(context.Context, *exec.Cmd, func(string)) (string, error) {
		return "", errors.New("unexpected online fallback")
	}
	ensure := func() string {
		t.Helper()
		py, err := r.EnsureServiceVenv(t.Context(), dir, "avm")
		if err != nil {
			t.Fatal(err)
		}
		return py
	}
	py := ensure()
	venv := config.VenvDir("avm")
	site := filepath.Join(venv, "Lib", "site-packages")
	stamp := readStamp(venv)
	if !canRepairAVM(dir, venv, stamp) {
		cfg, _ := os.ReadFile(filepath.Join(venv, "pyvenv.cfg"))
		t.Fatalf("unrecognized managed environment: %s", cfg)
	}
	if canRepairAVM(root, venv, stamp) || canRepairAVM(dir, venv, "different") || canRepairAVM(dir, config.VenvDir("spatial"), stamp) {
		t.Fatal("would have repaired a custom checkout or unrelated environment")
	}
	// Keep the distribution metadata, .pth and runtime stamp as on the
	// affected machine. Also poison the shared wheel under its valid stamp.
	if err := os.Rename(filepath.Join(site, "win32", "lib"), filepath.Join(venv, "saved-lib")); err != nil {
		t.Fatal(err)
	}
	files, err := filepath.Glob(filepath.Join(AvmWheelsDir(), "pywin32-*.whl"))
	if err != nil || len(files) != 1 {
		t.Fatal(files, err)
	}
	if err := os.WriteFile(files[0], []byte("corrupt"), 0600); err != nil {
		t.Fatal(err)
	}
	_, modules := serviceRequirements("avm")
	if err := probePython(t.Context(), py, modules); err == nil || !strings.Contains(err.Error(), "pywin32_bootstrap") || !strings.Contains(err.Error(), "pywintypes") {
		t.Fatalf("did not reproduce pywin32 failure: %v", err)
	}
	ensure()
	if !fileExists(filepath.Join(venv, "saved-lib", "pywintypes.py")) || readStamp(venv) != stamp {
		t.Fatal("expected in-place repair without rebuilding")
	}
	// A foreign startup hook survives package reinstallation. Only a fresh
	// venv should recover, leaving the original available for inspection.
	hook := "import sys\nsys.modules['win32com.shell'] = None\n"
	if err := os.WriteFile(filepath.Join(site, "sitecustomize.py"), []byte(hook), 0600); err != nil {
		t.Fatal(err)
	}
	ensure()
	ensure() // healthy fast path
	backups, err := filepath.Glob(filepath.Join(filepath.Dir(venv), "avm-repair-*.bak"))
	if err != nil || len(backups) != 1 || !fileExists(filepath.Join(backups[0], "Lib", "site-packages", "sitecustomize.py")) {
		t.Fatal("expected one recoverable backup", backups, err)
	}
	if err := probePython(t.Context(), py, modules); err != nil || readStamp(venv) != stamp {
		t.Fatal("replacement venv is not ready", err)
	}
	if err := os.WriteFile(filepath.Join(venv, "pyvenv.cfg"), []byte("home = unrelated\n"), 0600); err != nil {
		t.Fatal(err)
	}
	if canRepairAVM(dir, venv, stamp) {
		t.Fatal("would have replaced a user-provided environment")
	}
}
