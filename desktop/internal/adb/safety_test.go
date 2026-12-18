package adb

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestStopListenerRefusesUnidentifiedImage(t *testing.T) {
	for _, name := range []string{"", " ", "mypython.exe", "python.exe.bak", "avm-unrelated.exe", "system"} {
		if allowedListener(name) {
			t.Fatal("unsafe process", name)
		}
	}
	if !allowedListener("Python.EXE") {
		t.Fatal("missing Python")
	}
}

func TestQuestSelectionAndQuoting(t *testing.T) {
	d := ParseDevices("phone device model:Other\nusb1 device device:eureka\nusb2 device model:Quest_3S\n192.168.1.50:5555 device model:Quest_3S\nadb-2G0YC-xYz1._adb-tls-connect._tcp device model:Quest_3\nadb-2G0YC._adb._tcp. device product:eureka\nfour offline product:panther")
	if SelectHeadset(d, "") != nil || SelectHeadset(d, "phone") != nil || SelectHeadset(d, "four") != nil ||
		SelectHeadset(d, "192.168.1.50:5555") != nil || SelectHeadset(d[3:4], "") != nil ||
		SelectHeadset(d, "adb-2G0YC-xYz1._adb-tls-connect._tcp") != nil || SelectHeadset(d[4:5], "") != nil ||
		SelectHeadset(d, "adb-2G0YC._adb._tcp.") != nil || SelectHeadset(d[5:6], "") != nil ||
		SelectHeadset(d, "usb1") != &d[1] || SelectHeadset(d, "usb2") != &d[2] ||
		SelectHeadset(d[:2], "usb2") != nil || SelectHeadset(d[:2], "") != &d[1] {
		t.Fatal("unsafe fallback, wireless acceptance, or ambiguous device list")
	}
	// Even if a caller omits Wireless: true on a struct literal, OnlineQuest/SelectQuest must reject wireless serials.
	manual := []Device{
		{Serial: "192.168.1.50:5555", State: "device", Model: "Quest 3"},
		{Serial: "adb-2G0YC-abc._adb-tls-connect._tcp", State: "device", Product: "eureka"},
	}
	if manual[0].OnlineQuest() || manual[1].OnlineQuest() || SelectHeadset(manual, "") != nil {
		t.Fatal("struct-literal wireless devices bypassed OnlineQuest/SelectQuest")
	}
	if got := shellQuote("abplayer-dist://config?url=a'b&code=123"); got != `'abplayer-dist://config?url=a'\''b&code=123'` {
		t.Fatalf("bad shell quoting %q", got)
	}
	const pkg = "com.abplayer.vr"
	info, err := parsePackage("versionCode=99\nPackage ["+pkg+"]\n versionCode=2 minSdk=29\nversionName=1.0\n", pkg)
	if err != nil || info.code != 2 || info.name != "1.0" {
		t.Fatal(info, err)
	}
	if _, err := parsePackage("Package [com.abplayer.xr]\nversionName=1.0", pkg); err == nil {
		t.Fatal("accepted wrong package")
	}
	for _, input := range []string{"", "<manifest package='com.abplayer.vr'>", strings.Repeat("\x00", 100)} {
		if _, err := readManifest([]byte(input)); err == nil {
			t.Fatal("accepted corrupt package")
		}
	}
}

func TestBackupAuthKeysPreservesOldKeys(t *testing.T) {
	dir := t.TempDir()
	now := time.Date(2026, 12, 13, 13, 10, 0, 0, time.UTC)
	if backedUp, err := backupAuthKeys(dir, now); err != nil || backedUp {
		t.Fatalf("empty dir: backedUp=%v err=%v", backedUp, err)
	}
	if err := os.WriteFile(filepath.Join(dir, "adbkey"), []byte("priv"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "adbkey.pub"), []byte("pub"), 0o600); err != nil {
		t.Fatal(err)
	}
	backedUp, err := backupAuthKeys(dir, now)
	if err != nil || !backedUp {
		t.Fatalf("backup failed: backedUp=%v err=%v", backedUp, err)
	}
	if _, err := os.Stat(filepath.Join(dir, "adbkey")); !os.IsNotExist(err) {
		t.Fatal("original adbkey still present")
	}
	gotPriv, err := os.ReadFile(filepath.Join(dir, "adbkey.bak-20261213-131000"))
	if err != nil || string(gotPriv) != "priv" {
		t.Fatalf("backup private key mismatch: %q %v", gotPriv, err)
	}
	gotPub, err := os.ReadFile(filepath.Join(dir, "adbkey.pub.bak-20261213-131000"))
	if err != nil || string(gotPub) != "pub" {
		t.Fatalf("backup public key mismatch: %q %v", gotPub, err)
	}
}
