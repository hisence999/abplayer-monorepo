// Pipe-only adapter for the real one-shot pairing protocol. No device access.
package main

import (
	"context"
	"encoding/json"
	"fmt"
	"os"
	"time"

	"ab-player-desktop/internal/syncpush"
)

func main() {
	var src struct {
		Library string
		Token   string
		AVM     int
		Spatial int
	}
	if os.Getenv("ABPLAYER_PICO_TEST") != "1" || json.NewDecoder(os.Stdin).Decode(&src) != nil ||
		src.Token == "" || src.AVM < 1024 || src.Spatial < 1024 || src.AVM == src.Spatial {
		os.Exit(2)
	}
	enabled := true
	payload := syncpush.ConfigPayload{
		DesktopID: src.Library, DesktopName: "PICO Loopback Test",
		AvmOrigin: fmt.Sprintf("http://127.0.0.1:%d", src.AVM), AvmToken: src.Token, AvmEnabled: &enabled,
		SpatialOrigin: fmt.Sprintf("http://127.0.0.1:%d", src.Spatial),
	}
	session, err := syncpush.StartPairing("127.0.0.1", "127.0.0.1", payload, 90*time.Second)
	if err != nil {
		os.Exit(1)
	}
	defer session.Close()
	enc := json.NewEncoder(os.Stdout)
	if enc.Encode(map[string]any{"port": session.Port, "deep_link": session.DeepLink}) != nil {
		return
	}
	ack, _ := session.Wait(context.Background())
	_ = enc.Encode(ack)
}
