//go:build windows

package service

import (
	"context"
	"errors"
	"net"
	"os"
	"os/exec"
	"syscall"
	"unsafe"

	"golang.org/x/sys/windows"
)

type fingerprint struct {
	created windows.Filetime
	job     windows.Handle
}

// Winsock can bind 0.0.0.0 even when another process already owns
// 127.0.0.1:port. Health probes would then go to the wrong process.
func listenTestPort(addr string) (net.Listener, error) {
	const exclusiveAddrUse = ^int(windows.SO_REUSEADDR) // Winsock SO_EXCLUSIVEADDRUSE
	lc := net.ListenConfig{Control: func(_, _ string, c syscall.RawConn) error {
		var optionErr error
		if err := c.Control(func(fd uintptr) {
			optionErr = windows.SetsockoptInt(windows.Handle(fd), windows.SOL_SOCKET, exclusiveAddrUse, 1)
		}); err != nil {
			return err
		}
		return optionErr
	}}
	return lc.Listen(context.Background(), "tcp4", addr)
}

func creationTime(h windows.Handle) (windows.Filetime, error) {
	var t, exit, kernel, user windows.Filetime
	err := windows.GetProcessTimes(h, &t, &exit, &kernel, &user)
	return t, err
}

// A Windows venv launcher can spawn another Python process. Put it in a
// private job before its first instruction, so its descendants stay owned.
func start(cmd *exec.Cmd) (fingerprint, error) {
	var f fingerprint
	job, err := windows.CreateJobObject(nil, nil)
	if err != nil {
		return f, err
	}
	info := windows.JOBOBJECT_EXTENDED_LIMIT_INFORMATION{}
	info.BasicLimitInformation.LimitFlags = windows.JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
	if _, err := windows.SetInformationJobObject(
		job,
		windows.JobObjectExtendedLimitInformation,
		uintptr(unsafe.Pointer(&info)),
		uint32(unsafe.Sizeof(info)),
	); err != nil {
		_ = windows.CloseHandle(job)
		return f, err
	}
	f.job = job
	if cmd.SysProcAttr == nil {
		cmd.SysProcAttr = &syscall.SysProcAttr{}
	}
	cmd.SysProcAttr.CreationFlags |= windows.CREATE_SUSPENDED
	if err := cmd.Start(); err != nil {
		f.close()
		return fingerprint{}, err
	}
	handleErr := cmd.Process.WithHandle(func(h uintptr) {
		f.created, err = creationTime(windows.Handle(h))
		if err == nil {
			err = windows.AssignProcessToJobObject(job, windows.Handle(h))
		}
		if err == nil {
			err = resume(uint32(cmd.Process.Pid))
		}
	})
	if handleErr != nil {
		err = handleErr
	}
	if err != nil {
		_ = cmd.Process.Kill()
		_ = cmd.Wait()
		f.close()
		return fingerprint{}, err
	}
	return f, nil
}

func resume(pid uint32) error {
	snap, err := windows.CreateToolhelp32Snapshot(windows.TH32CS_SNAPTHREAD, 0)
	if err != nil {
		return err
	}
	defer windows.CloseHandle(snap)
	var entry windows.ThreadEntry32
	entry.Size = uint32(unsafe.Sizeof(entry))
	for err = windows.Thread32First(snap, &entry); err == nil; err = windows.Thread32Next(snap, &entry) {
		if entry.OwnerProcessID != pid {
			continue
		}
		thread, err := windows.OpenThread(windows.THREAD_SUSPEND_RESUME, false, entry.ThreadID)
		if err != nil {
			return err
		}
		defer windows.CloseHandle(thread)
		_, err = windows.ResumeThread(thread)
		return err
	}
	return err
}

func (f fingerprint) close() { _ = windows.CloseHandle(f.job) }

func (f fingerprint) stop(p *os.Process) error {
	var err error
	if e := p.WithHandle(func(h uintptr) {
		t, e := creationTime(windows.Handle(h))
		if e != nil || t != f.created || f.job == 0 {
			err = errors.New("进程指纹不匹配，已跳过停止")
			return
		}
		err = windows.TerminateJobObject(f.job, 1)
	}); e != nil {
		return e
	}
	return err
}
