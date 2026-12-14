//go:build windows

package adb

import (
	"os/exec"
	"path/filepath"
	"syscall"

	"golang.org/x/sys/windows"
)

func openListener(pid int) (string, func() error, func(), error) {
	h, err := windows.OpenProcess(windows.PROCESS_QUERY_LIMITED_INFORMATION|windows.PROCESS_TERMINATE, false, uint32(pid))
	if err != nil {
		return "", nil, nil, err
	}
	release := func() { _ = windows.CloseHandle(h) }
	path := make([]uint16, 32768)
	n := uint32(len(path))
	if err := windows.QueryFullProcessImageName(h, 0, &path[0], &n); err != nil {
		release()
		return "", nil, nil, err
	}
	return filepath.Base(windows.UTF16ToString(path[:n])), func() error { return windows.TerminateProcess(h, 1) }, release, nil
}

// HideWindow prevents spawned CLI tools (adb, gh, python) from flashing a console window on Windows.
func HideWindow(cmd *exec.Cmd) {
	if cmd == nil {
		return
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{
		HideWindow:    true,
		CreationFlags: 0x08000000, // CREATE_NO_WINDOW
	}
}
