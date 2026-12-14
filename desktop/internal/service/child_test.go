package service

import (
	"bufio"
	"os"
	"os/exec"
	"runtime"
	"strings"
	"testing"
	"time"
)

func TestChildStopNeedsOriginalIdentity(t *testing.T) {
	if os.Getenv("ABP_CHILD_TEST") == "true" {
		time.Sleep(30 * time.Second)
		return
	}
	var c Child
	c.Observe(true)
	if c.Ownership() != External || c.Stop() != nil {
		t.Fatal("external stop")
	}
	c.Observe(false)
	cmd := exec.Command(os.Args[0], "-test.run=^TestChildStopNeedsOriginalIdentity$")
	cmd.Env = append(os.Environ(), "ABP_CHILD_TEST=true")
	if err := c.Start(cmd); err != nil {
		t.Fatal(err)
	}
	defer func() {
		if cmd.ProcessState == nil {
			_ = cmd.Process.Kill()
			_ = cmd.Wait()
		}
		c.Exited(cmd.Process)
	}()
	c.Observe(false)
	if c.Ownership() != Managed {
		t.Fatal("health check detached managed child")
	}
	c.managedPID++
	if c.Stop() == nil {
		t.Fatal("accepted changed PID")
	}
	c.managedPID--
	f := c.fingerprint
	c.fingerprint = fingerprint{}
	if c.Stop() == nil {
		t.Fatal("accepted stale process fingerprint")
	}
	c.fingerprint = f
	if err := c.Stop(); err != nil {
		t.Fatal(err)
	}
	_ = cmd.Wait()
	c.Exited(cmd.Process)
	if c.Ownership() != None {
		t.Fatal("stale identity")
	}
}

func TestChildStopKillsGrandchildHoldingStdoutPipe(t *testing.T) {
	if runtime.GOOS != "windows" {
		t.Skip("Windows Job Object tree kill test")
	}
	switch os.Getenv("ABP_TREE_ROLE") {
	case "parent":
		sub := exec.Command(os.Args[0], "-test.run=^TestChildStopKillsGrandchildHoldingStdoutPipe$")
		sub.Env = append(os.Environ(), "ABP_TREE_ROLE=grandchild")
		sub.Stdout = os.Stdout
		sub.Stderr = os.Stderr
		if err := sub.Start(); err != nil {
			os.Exit(2)
		}
		_, _ = os.Stdout.WriteString("READY\n")
		_ = sub.Wait()
		return
	case "grandchild":
		time.Sleep(30 * time.Second)
		return
	}
	var c Child
	cmd := exec.Command(os.Args[0], "-test.run=^TestChildStopKillsGrandchildHoldingStdoutPipe$")
	cmd.Env = append(os.Environ(), "ABP_TREE_ROLE=parent")
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		t.Fatal(err)
	}
	if err := c.Start(cmd); err != nil {
		t.Fatal(err)
	}
	sc := bufio.NewScanner(pipe)
	if !sc.Scan() || strings.TrimSpace(sc.Text()) != "READY" {
		_ = c.Stop()
		t.Fatalf("did not observe READY from parent: %q err=%v", sc.Text(), sc.Err())
	}
	eof := make(chan struct{})
	go func() {
		for sc.Scan() {
		}
		close(eof)
	}()
	if err := c.Stop(); err != nil {
		t.Fatal(err)
	}
	select {
	case <-eof:
	case <-time.After(3 * time.Second):
		t.Fatal("stdout pipe stayed open after Stop: grandchild process leaked")
	}
	_ = cmd.Wait()
	c.Exited(cmd.Process)
}

func TestRedactMultiline(t *testing.T) {
	for _, key := range []string{"access_token", "X-Access-Token", "Authorization", "SESSDATA", "bili_jct", "Cookie", "token"} {
		got := Redact("before\n" + key + ": hidden\n   " + strings.Repeat("abcde0", 7) + "\nafter")
		if got != "before\n[redacted token line]\n[redacted token line]\nafter" {
			t.Errorf("missed %s", key)
		}
	}
}
