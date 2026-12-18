package syncpush

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/config"
)

// Use the test binary as adb. The simulated headset can contact only the
// one-time loopback server created for this test. Record command names only.
func TestMain(m *testing.M) {
	if os.Getenv("ABPLAYER_PAIR_FIXTURE") == "" {
		os.Exit(m.Run())
	}
	if err := pairFixture(os.Args[1:]); err != nil {
		os.Exit(1)
	}
	os.Exit(0)
}

func pairFixture(args []string) error {
	serial, port := os.Getenv("ABPLAYER_PAIR_FIXTURE"), os.Getenv("ABPLAYER_PAIR_PORT")
	cmd, dst := strings.Join(args, " "), "-s "+serial+" "
	event := "unexpected"
	defer func() {
		f, err := os.OpenFile(os.Getenv("ABPLAYER_PAIR_LOG"), os.O_CREATE|os.O_APPEND|os.O_WRONLY, 0600)
		if err == nil {
			fmt.Fprintln(f, event)
			f.Close()
		}
	}()
	switch cmd {
	case "devices -l":
		event = "devices"
		fmt.Println("swan device product:swan model:B3110 device:swan")
		fmt.Println("quest device product:eureka model:Quest_3 device:eureka")
		fmt.Println("192.0.2.1:5555 device product:eureka model:Quest_3 device:eureka")
	case "-s swan shell getprop ro.product.brand":
		event = "brand"
		fmt.Println("Pico")
	case dst + "shell dumpsys package 'com.abplayer.vr'":
		event = "package"
		fmt.Println("Package [com.abplayer.vr]\nversionCode=12\nversionName=1.2.1+12")
	case dst + "reverse --no-rebind tcp:" + port + " tcp:" + port:
		event = "reverse"
	case dst + "shell input keyevent KEYCODE_WAKEUP":
		event = "wake"
	case dst + "reverse --remove tcp:" + port:
		event = "remove"
	default:
		if len(args) != 11 || strings.Join(args[:8], " ") != dst+"shell am start -a android.intent.action.VIEW -d" ||
			args[9] != "-p" || args[10] != "'com.abplayer.vr'" {
			return fmt.Errorf("unexpected command")
		}
		event = "intent"
		link, err := url.Parse(strings.Trim(args[8], "'"))
		base := "http://127.0.0.1:" + port
		if err != nil || link.Scheme != config.PairingScheme || link.Host != "config" || len(link.Query()) != 2 ||
			link.Query().Get("url") != base+"/pair" || len(link.Query().Get("code")) != 48 {
			return fmt.Errorf("wrong pairing link")
		}
		client := &http.Client{Timeout: 3 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		send := func(method, path string, data []byte, result any) error {
			req, err := http.NewRequest(method, base+path, bytes.NewReader(data))
			if err != nil {
				return err
			}
			req.Header.Set("X-Pair-Token", link.Query().Get("code"))
			resp, err := client.Do(req)
			if err != nil {
				return err
			}
			defer resp.Body.Close()
			if resp.StatusCode != http.StatusOK {
				return fmt.Errorf("pairing HTTP %d", resp.StatusCode)
			}
			if result != nil {
				return json.NewDecoder(resp.Body).Decode(result)
			}
			return nil
		}
		var p ConfigPayload
		if err := send("GET", "/pair", nil, &p); err != nil || !p.TrustedUSB || p.AvmOrigin != "http://127.0.0.1:18770" ||
			p.SpatialOrigin != "http://127.0.0.1:18790" || p.AvmToken != "synthetic" || p.BilibiliCookie != "" {
			return fmt.Errorf("invalid USB payload")
		}
		ok := ItemResult{Requested: true, Saved: true, Verified: true}
		ack, err := json.Marshal(AckResult{ProtocolVersion: p.ProtocolVersion, DesktopID: p.DesktopID, DesktopName: p.DesktopName,
			SessionID: p.SessionID, OK: true, Status: "applied", Results: Results{Avm: ok, Spatial: ok}})
		if err != nil {
			return err
		}
		return send("POST", "/ack", ack, nil)
	}
	return nil
}

func TestPairViaSelectedUSBPlatform(t *testing.T) {
	exe, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	t.Setenv("GORACE", "atexit_sleep_ms=0")
	for _, tc := range []struct {
		name, serial string
		pico, accept bool
	}{
		{"pico", "swan", true, true}, {"quest", "quest", false, true},
		{"serial-reused", "swan", false, false}, {"wireless", "192.0.2.1:5555", false, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s, err := StartPairing("127.0.0.1", "127.0.0.1", ConfigPayload{
				DesktopID: config.NewUUID(), DesktopName: "Fixture", AvmToken: "synthetic",
				AvmOrigin: "http://127.0.0.1:18770", SpatialOrigin: "http://127.0.0.1:18790",
			}, 10*time.Second)
			if err != nil {
				t.Fatal(err)
			}
			defer s.Close()
			log := filepath.Join(t.TempDir(), "commands.txt")
			t.Setenv("ABPLAYER_PAIR_FIXTURE", tc.serial)
			t.Setenv("ABPLAYER_PAIR_PORT", fmt.Sprint(s.Port))
			t.Setenv("ABPLAYER_PAIR_LOG", log)
			ack, err := s.PushViaADB(t.Context(), adb.NewClient(exe), tc.serial, config.DefaultAppID, tc.pico)
			data, readErr := os.ReadFile(log)
			want := "devices brand"
			if tc.accept {
				want += " package reverse wake intent remove"
			}
			if readErr != nil || (err == nil) != tc.accept || ack.OK != tc.accept || ack.SessionID != s.SessionID ||
				strings.Join(strings.Fields(string(data)), " ") != want {
				t.Fatal("pairing fixture", err, readErr, ack.Status, string(data))
			}
		})
	}
}
