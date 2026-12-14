package adb

import "testing"

func TestParseDevices(t *testing.T) {
	raw := `List of devices attached
2G0YC1ZF800001         device product:eureka model:Quest_3 device:eureka transport_id:1
10.0.0.55:5555         device product:panther model:Quest_3S transport_id:2
ABCDEF123456           unauthorized transport_id:3
`
	devs := ParseDevices(raw)
	if len(devs) != 3 {
		t.Fatalf("expected 3 devices, got %d", len(devs))
	}
	if devs[0].Model != "Quest 3" || devs[0].Wireless || devs[0].State != "device" {
		t.Fatalf("unexpected device[0]: %+v", devs[0])
	}
	if !devs[1].Wireless || devs[1].Model != "Quest 3S" {
		t.Fatalf("unexpected device[1]: %+v", devs[1])
	}
	if devs[2].State != "unauthorized" {
		t.Fatalf("unexpected device[2]: %+v", devs[2])
	}
}

func TestParseListeningPID(t *testing.T) {
	sample := `
Active Connections
  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8770           0.0.0.0:0              LISTENING       35224
  TCP    127.0.0.1:8790         0.0.0.0:0              LISTENING       9120
`
	if got := ParseListeningPID(sample, 8770); got != 35224 {
		t.Fatalf("expected 35224 for 8770, got %d", got)
	}
	if got := ParseListeningPID(sample, 8790); got != 9120 {
		t.Fatalf("expected 9120 for 8790, got %d", got)
	}
	if got := ParseListeningPID(sample, 9999); got != 0 {
		t.Fatalf("expected 0 for unused port, got %d", got)
	}
}
