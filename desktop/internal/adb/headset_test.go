package adb

import (
	"archive/zip"
	"encoding/binary"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"ab-player-desktop/internal/config"
)

func TestPhysicalHeadsets(t *testing.T) {
	list := ParseDevices(`p device model:PICO_Space_Pro
q device model:Meta_Quest_3
Quest_3 device
PICO_Space_Pro device
phone device model:QuestPhone
android device product:panther model:Pixel_7 device:panther
unknown device product:panther device:panther
quest-phone device model:Phone device:eureka
other device product:eureka_sim
old device model:PICO_4_Ultra
emu device model:Quest_3 device:ranchu
emulator-5554 device model:PICO_Space_Pro
emulator-5556 device model:Quest_3
s device product:swan model:swan_x86_64 device:pico_spaceos_emulator_x86_64
a device product:swan model:Quest_3 device:swan
b device product:eureka model:PICO_Space_Pro device:eureka
c device product:swan model:B3110 device:panther
d device product:swan model:B3110 device:swan
e unauthorized model:PICO_Space_Pro
f offline model:PICO_Space_Pro
192.0.2.1:5555 device model:PICO_Space_Pro
adb-p._adb-tls-connect._tcp.local. device model:PICO_Space_Pro`)
	if SelectHeadset(list, "") != nil || SelectHeadset(list, "p") != &list[0] ||
		SelectQuest(list, "") != &list[1] || SelectQuest(list, "p") != nil ||
		SelectHeadset(list[1:], "p") != nil || SelectHeadset(list[1:], "") != &list[1] {
		t.Fatal("ambiguous or disconnected target selected")
	}
	for _, d := range list[2:] {
		if d.OnlineHeadset() {
			t.Fatalf("accepted unsupported device: %+v", d)
		}
	}
}

// Run the test executable itself as a strict, serial-aware adb stub. No external
// adb daemon or device is used, even when a real headset is attached.
func TestMain(m *testing.M) {
	trace := os.Getenv("ABPLAYER_TEST_ADB_TRACE")
	if trace == "" {
		os.Exit(m.Run())
	}
	command := strings.Join(os.Args[1:], " ")
	f, err := os.OpenFile(trace, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0600)
	if err != nil {
		panic(err)
	}
	fmt.Fprintln(f, command)
	f.Close()
	mode := os.Getenv("ABPLAYER_TEST_ADB_MODE")
	switch command {
	case "devices -l":
		if mode != "unplug" {
			fmt.Println("p device product:swan model:B3110 device:swan transport_id:1")
		}
		fmt.Println("q device product:eureka model:Quest_3 device:eureka transport_id:2")
		fmt.Println("192.0.2.1:5555 device product:swan model:B3110 device:swan")
		fmt.Println("emulator-5554 device product:swan model:B3110 device:swan")
	case "-s p shell getprop ro.product.brand":
		if mode == "other-brand" {
			fmt.Println("other")
			return
		}
		fmt.Println("Pico")
		if mode == "failed-brand" {
			os.Exit(1)
		}
	case "-s p shell dumpsys package 'com.abplayer.vr'", "-s q shell dumpsys package 'com.abplayer.vr'":
		code := os.Getenv("ABPLAYER_TEST_ADB_CODE")
		if mode == "downgrade" {
			code = "2100000000"
		}
		fmt.Println("Package [com.abplayer.vr]\nversionName=" + os.Getenv("ABPLAYER_TEST_ADB_VERSION") + "\nversionCode=" + code)
	case "-s p install -r " + os.Getenv("ABPLAYER_TEST_ADB_FILE"), "-s q install -r " + os.Getenv("ABPLAYER_TEST_ADB_FILE"):
		if mode == "conflict" {
			fmt.Println("Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE]")
			os.Exit(1)
		}
		fmt.Println("Success")
	default:
		fmt.Fprintln(os.Stderr, "unexpected adb command:", command)
		os.Exit(1)
	}
}

func fakeADB(t *testing.T, mode string, version packageVersion) *Client {
	t.Helper()
	bin, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("GORACE", "atexit_sleep_ms=0")
	t.Setenv("ABPLAYER_TEST_ADB_TRACE", filepath.Join(t.TempDir(), "adb.log"))
	t.Setenv("ABPLAYER_TEST_ADB_MODE", mode)
	t.Setenv("ABPLAYER_TEST_ADB_CODE", fmt.Sprint(version.code))
	t.Setenv("ABPLAYER_TEST_ADB_VERSION", version.name)
	return NewClient(bin)
}

func adbTrace(t *testing.T) string {
	t.Helper()
	trace, err := os.ReadFile(os.Getenv("ABPLAYER_TEST_ADB_TRACE"))
	if err != nil {
		t.Fatal(err)
	}
	return string(trace)
}

func TestSwanRequiresBrand(t *testing.T) {
	for _, mode := range []string{"normal", "other-brand", "failed-brand"} {
		t.Run(mode, func(t *testing.T) {
			client := fakeADB(t, mode, packageVersion{config.DefaultAppID, "1.2.3", 24})
			devs, err := client.Devices(t.Context(), config.DefaultAppID)
			if err != nil || len(devs) != 4 {
				t.Fatal(devs, err)
			}
			good := mode == "normal"
			if d := devs[0]; d.IsPico() != good || d.Installed != good || d.Model != "B3110" ||
				(d.DisplayModel() == "PICO Space Pro") != good || d.OnlineQuest() {
				t.Fatal(d)
			}
			if !devs[1].Installed || devs[1].DisplayModel() != "Quest 3" || devs[2].PackageChecked || devs[3].PackageChecked {
				t.Fatal(devs)
			}
			want := "devices -l\n-s p shell getprop ro.product.brand\n"
			if good {
				want += "-s p shell dumpsys package 'com.abplayer.vr'\n"
			}
			if trace := adbTrace(t); trace != want+"-s q shell dumpsys package 'com.abplayer.vr'\n" {
				t.Fatal(trace)
			}
		})
	}
}

// A minimal Android binary XML root with a UTF-8 string pool. Both test
// packages deliberately use the same package name, version and filename.
func manifestFixture() []byte {
	put := binary.LittleEndian.PutUint32
	text := []string{"manifest", "package", config.DefaultAppID, "versionName", "1.2.3", "versionCode"}
	base := 28 + 4*len(text)
	pool := make([]byte, base)
	put(pool, 28<<16|1)
	put(pool[8:], uint32(len(text)))
	put(pool[16:], 256)
	put(pool[20:], uint32(base))
	for i, s := range text {
		put(pool[28+i*4:], uint32(len(pool)-base))
		pool = append(pool, byte(len(s)), byte(len(s)))
		pool = append(pool, s...)
		pool = append(pool, 0)
	}
	put(pool[4:], uint32(len(pool)))
	root := make([]byte, 36+3*20)
	put(root, 16<<16|0x102)
	put(root[4:], uint32(len(root)))
	put(root[24:], 20<<16|20)
	put(root[28:], 3)
	for i, val := range []uint32{2, 4, 24} {
		attr := root[36+i*20:]
		put(attr, 0xffffffff)
		put(attr[4:], uint32(1+2*i))
		put(attr[8:], 0xffffffff)
		attr[15] = 3
		put(attr[16:], val)
	}
	root[36+2*20+15] = 0x10
	xml := make([]byte, 8)
	put(xml, 8<<16|3)
	put(xml[4:], uint32(8+len(pool)+len(root)))
	return append(append(xml, pool...), root...)
}

func apkFixture(t *testing.T, libs ...string) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "renamed Quest.apk")
	f, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	defer f.Close()
	z := zip.NewWriter(f)
	for _, file := range append(libs, "AndroidManifest.xml") {
		w, err := z.Create(file)
		if err != nil {
			t.Fatal(err)
		}
		payload := []byte{1}
		if file == "AndroidManifest.xml" {
			payload = manifestFixture()
		}
		if _, err := w.Write(payload); err != nil {
			t.Fatal(err)
		}
	}
	if err := z.Close(); err != nil {
		t.Fatal(err)
	}
	return path
}

func TestHeadsetInstall(t *testing.T) {
	const pxr, ovr = "lib/arm64-v8a/libPxrPlatform.so", "lib/arm64-v8a/libOVRPlugin.so"
	for _, libs := range [][]string{nil, {pxr, ovr}, {pxr, pxr}, {ovr, ovr}, {"assets/libPxrPlatform.so"}} {
		path := apkFixture(t, libs...)
		if CheckAPKPlatform(path, true) == nil || CheckAPKPlatform(path, false) == nil {
			t.Fatal("ambiguous platform accepted", libs)
		}
	}
	pico, quest := os.Getenv("ABPLAYER_PICO_APK"), os.Getenv("ABPLAYER_QUEST_APK")
	if pico == "" {
		pico = apkFixture(t, pxr)
	}
	if quest == "" {
		quest = apkFixture(t, ovr)
	}
	for _, tc := range []struct{ mode, serial, path, want string }{
		{"pico", "p", pico, ""}, {"quest", "q", quest, ""},
		{"wrong-pico", "p", quest, "PICO Space Pro 专用"}, {"wrong-quest", "q", pico, "Quest 专用"},
		{"unplug", "p", pico, "未连接"}, {"ambiguous", "", pico, "未连接"},
		{"downgrade", "p", pico, "拒绝降级"}, {"conflict", "p", pico, "同签名"},
	} {
		t.Run(tc.mode, func(t *testing.T) {
			info, err := inspectAPK(tc.path)
			if err != nil || info.pkg != config.DefaultAppID || CheckAPKPlatform(tc.path, tc.path == pico) != nil {
				t.Fatal(info, err)
			}
			client := fakeADB(t, tc.mode, info.packageVersion)
			t.Setenv("ABPLAYER_TEST_ADB_FILE", tc.path)
			err = client.InstallAPK(t.Context(), tc.serial, tc.path, nil)
			trace := adbTrace(t)
			if (tc.want == "" && err != nil) || (tc.want != "" && (err == nil || !strings.Contains(err.Error(), tc.want))) {
				t.Fatal(err, trace)
			}
			install := tc.want == "" || tc.mode == "conflict"
			if strings.Contains(trace, "uninstall") || strings.Contains(trace, " install ") != install ||
				(install && !strings.Contains(trace, "-s "+tc.serial+" install -r "+tc.path+"\n")) ||
				(tc.want == "" && strings.Count(trace, "-s "+tc.serial+" shell dumpsys package") != 2) {
				t.Fatal(trace)
			}
		})
	}
}
