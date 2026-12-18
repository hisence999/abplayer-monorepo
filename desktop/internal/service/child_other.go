//go:build !windows

package service

import (
	"errors"
	"net"
	"os"
	"os/exec"
)

type fingerprint struct{ process *os.Process }

func listenTestPort(addr string) (net.Listener, error) {
	return net.Listen("tcp4", addr)
}

func start(cmd *exec.Cmd) (fingerprint, error) {
	err := cmd.Start()
	return fingerprint{cmd.Process}, err
}
func (f fingerprint) close() {}
func (f fingerprint) stop(p *os.Process) error {
	if p != f.process {
		return errors.New("process identity changed")
	}
	return p.Kill()
}
