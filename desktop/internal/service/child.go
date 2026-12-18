// Package service tracks process ownership independently of HTTP availability.
package service

import (
	"errors"
	"fmt"
	"net"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"strings"

	"ab-player-desktop/internal/config"
)

type Ownership string

const (
	None     Ownership = "none"
	Managed  Ownership = "managed"
	External Ownership = "external"
)

// The test desktop must never take over a listener from another instance.
// Probe the intended bind address before provisioning and again before spawn:
// the first offline environment setup can take minutes.
func CheckTestPort(cfg config.Settings, port int) error {
	if !config.IsPicoTest() {
		return nil
	}
	listener, err := listenTestPort(net.JoinHostPort(cfg.BindHost(), strconv.Itoa(port)))
	if err != nil {
		return fmt.Errorf("PICO 测试端口 %d 已占用或不可用，请确认端口空闲后重试", port)
	}
	return listener.Close()
}

// All methods are called under the owning manager's lock. Only Start can
// establish ownership. A listener (even on a previously owned port) cannot.
type Child struct {
	ownership   Ownership
	managedPID  int
	process     *os.Process
	fingerprint fingerprint
}

func (c *Child) Ownership() Ownership {
	if c.ownership == "" {
		return None
	}
	return c.ownership
}

func (c *Child) Observe(online bool) {
	if c.Ownership() == Managed {
		return
	}
	c.ownership = None
	if online {
		c.ownership = External
	}
}

func (c *Child) Start(cmd *exec.Cmd) error {
	if c.Ownership() != None {
		return errors.New("端口已有服务或正在启动")
	}
	fp, err := start(cmd)
	if err != nil {
		return err
	}
	c.ownership, c.process, c.managedPID, c.fingerprint = Managed, cmd.Process, cmd.Process.Pid, fp
	return nil
}

func (c *Child) Exited(p *os.Process) {
	if c.process == p && p != nil {
		c.fingerprint.close()
		*c = Child{ownership: None}
	}
}

func (c *Child) Stop() error {
	if c.Ownership() != Managed {
		return nil
	}
	if c.process == nil || c.managedPID <= 0 || c.process.Pid != c.managedPID {
		return errors.New("无法核实托管进程，已跳过停止")
	}
	return c.fingerprint.stop(c.process)
}

var secret = regexp.MustCompile(`(?i)access[-_]token|authorization|sessdata|bili_jct|cookie|令牌|token\s*[:=]|[?&]code=|[0-9a-f]{24,}`)

func Redact(msg string) string {
	lines := strings.Split(msg, "\n")
	for i, line := range lines {
		if secret.MatchString(line) {
			lines[i] = "[redacted token line]"
		}
	}
	return strings.Join(lines, "\n")
}
