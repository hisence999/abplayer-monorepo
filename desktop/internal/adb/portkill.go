package adb

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"os/exec"
	"strconv"
	"strings"
	"time"
)

// FindListeningPID finds the PID listening on a local TCP port (Windows netstat -ano).
func FindListeningPID(ctx context.Context, port int) (int, error) {
	if port <= 0 {
		return 0, errors.New("invalid port")
	}
	ctx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "netstat", "-ano", "-p", "TCP")
	HideWindow(cmd)
	out, err := cmd.Output()
	if err != nil {
		return 0, err
	}
	return ParseListeningPID(string(out), port), nil
}

// ParseListeningPID extracts the listening PID for :<port> from `netstat -ano` output.
func ParseListeningPID(netstatOut string, port int) int {
	suffix := ":" + strconv.Itoa(port)
	sc := bufio.NewScanner(strings.NewReader(netstatOut))
	for sc.Scan() {
		fields := strings.Fields(sc.Text())
		if len(fields) < 5 {
			continue
		}
		if !strings.EqualFold(fields[0], "TCP") {
			continue
		}
		if !strings.HasSuffix(fields[1], suffix) {
			continue
		}
		state := strings.ToUpper(fields[3])
		if state != "LISTENING" {
			continue
		}
		if pid, err := strconv.Atoi(fields[4]); err == nil && pid > 0 {
			return pid
		}
	}
	return 0
}

func allowedListener(name string) bool {
	switch strings.ToLower(strings.TrimSpace(name)) {
	case "python.exe", "pythonw.exe", "uvicorn.exe", "avm.exe", "avm-server.exe":
		return true
	}
	return false
}

// StopListeningService is only for a user-initiated stop. Pin the process
// handle across confirmation and recheck the listener before terminating it.
func StopListeningService(ctx context.Context, port int, confirm func(string) bool) error {
	pid, err := FindListeningPID(ctx, port)
	if err != nil {
		return err
	}
	if pid <= 0 {
		return nil
	}
	name, stop, release, err := openListener(pid)
	if err != nil {
		return fmt.Errorf("无法核实进程 PID %d，已跳过停止: %w", pid, err)
	}
	defer release()
	if name == "" || !allowedListener(name) {
		return fmt.Errorf("端口 %d 被其他程序占用 (%s, PID %d)，已跳过停止", port, name, pid)
	}
	if confirm == nil || !confirm(fmt.Sprintf("%s · PID %d · 端口 %d", name, pid, port)) {
		return context.Canceled
	}
	if current, err := FindListeningPID(ctx, port); err != nil || current != pid {
		return errors.New("监听进程已变化，取消停止")
	}
	return stop()
}
