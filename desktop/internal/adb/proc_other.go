//go:build !windows

package adb

import (
	"errors"
	"os/exec"
)

func openListener(int) (string, func() error, func(), error) {
	return "", nil, nil, errors.New("external stop requires Windows")
}

// HideWindow is a no-op on non-Windows platforms.
func HideWindow(cmd *exec.Cmd) {}
