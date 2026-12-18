package bootstrap

import (
	"context"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/embedded"
)

//go:embed avm_wheels.json
var avmWheelLock []byte

// A first install can fail before writing its runtime stamp. Identify our venv by
// its location and the base interpreter recorded by uv, not the stamp alone.
func canRepairAVM(serviceDir, venv, stamp string) bool {
	if !embedded.HasAvmWheels() || !embedded.HasPython() || !embedded.HasUV() ||
		!strings.EqualFold(filepath.Clean(serviceDir), filepath.Join(config.AppDataDir(), "services", "avm")) ||
		venv != config.VenvDir("avm") {
		return false
	}
	var lock struct {
		Requirements string `json:"requirements_sha256"`
	}
	if json.Unmarshal(avmWheelLock, &lock) != nil || stamp != lock.Requirements {
		return false
	}
	for _, dir := range []string{
		filepath.Dir(venv), venv, filepath.Join(venv, "Scripts"),
		filepath.Join(venv, "Lib"), filepath.Join(venv, "Lib", "site-packages"),
	} {
		if info, err := os.Lstat(dir); err != nil || !info.IsDir() || info.Mode()&os.ModeSymlink != 0 {
			return false
		}
	}
	for _, file := range []string{"pyvenv.cfg", filepath.Join("Scripts", "python.exe")} {
		if info, err := os.Lstat(filepath.Join(venv, file)); err != nil || !info.Mode().IsRegular() {
			return false
		}
	}
	cfg, err := os.ReadFile(filepath.Join(venv, "pyvenv.cfg"))
	if err != nil {
		return false
	}
	for line := range strings.Lines(string(cfg)) {
		key, home, ok := strings.Cut(line, "=")
		if ok && strings.TrimSpace(key) == "home" {
			return strings.EqualFold(filepath.Clean(strings.TrimSpace(home)), BundledPythonDir())
		}
	}
	return false
}

// --no-config disables config files but leaves UV_TARGET, UV_FIND_LINKS and
// other environment overrides in effect. Keep the repair entirely local.
func avmRepairEnv() []string {
	env := slices.DeleteFunc(os.Environ(), func(entry string) bool {
		key, _, _ := strings.Cut(entry, "=")
		key = strings.ToUpper(key)
		return strings.HasPrefix(key, "UV_") || strings.HasPrefix(key, "PIP_")
	})
	return append(env, "UV_LINK_MODE=copy")
}

// A normal uv install can succeed with missing files if package metadata
// survives. Use a fresh copy of the embedded wheels even if the shared
// wheelhouse's extraction stamp still matches. Never retry recursively.
func (r *RuntimeManager) repairAVM(ctx context.Context, uv, serviceDir, venv string, modules []string, finish func() error) error {
	r.setStatus(Progress{Active: true, Service: "avm", Stage: "正在用内置离线包修复 AVM 片匣…", Fraction: 0.8})
	work, err := os.MkdirTemp(filepath.Dir(venv), "avm-repair-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(work) // only the private scratch copy, never the original venv
	if _, err := embedded.ExtractAvmWheels(work); err != nil {
		return err
	}
	install := func() error {
		py := filepath.Join(venv, "Scripts", "python.exe")
		req := filepath.Join(serviceDir, "requirements.txt")
		if err := r.uvPipInstallOffline(ctx, uv, serviceDir, py, work, req, true); err != nil {
			return err
		}
		return probePython(ctx, py, modules)
	}
	if err := install(); err == nil {
		return finish()
	}
	if err := ctx.Err(); err != nil {
		return err
	}

	// The original venv may contain unmanaged remnants such as a broken .pth.
	// uv scripts embed the absolute path, so create the replacement in place.
	r.setStatus(Progress{Active: true, Service: "avm", Stage: "正在重建 AVM 片匣运行环境…", Fraction: 0.9})
	return rebuildAVM(ctx, venv, work, func() error {
		if err := r.createManagedVenv(ctx, uv, serviceDir, venv, managedPythonVer); err != nil {
			return err
		}
		if err := install(); err != nil {
			return err
		}
		return finish()
	})
}

func rebuildAVM(ctx context.Context, venv, work string, build func() error) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	backup := filepath.Join(filepath.Dir(venv), filepath.Base(work)+".bak")
	if err := os.Rename(venv, backup); err != nil {
		return fmt.Errorf("无法备份原运行环境，请关闭正在使用它的程序后重试：%w", err)
	}
	err := build()
	if ctx.Err() != nil {
		err = ctx.Err()
	}
	if err == nil {
		return nil
	}
	// Only the newly created, failed replacement belongs in scratch. If a
	// file lock prevents rollback, the backup remains outside that directory.
	moveErr := os.Rename(venv, filepath.Join(work, "failed"))
	if moveErr == nil || errors.Is(moveErr, os.ErrNotExist) {
		moveErr = os.Rename(backup, venv)
	}
	if moveErr != nil {
		return fmt.Errorf("原环境保留在 %s，恢复失败（%v）：%w", backup, moveErr, err)
	}
	return fmt.Errorf("已恢复原运行环境：%w", err)
}
