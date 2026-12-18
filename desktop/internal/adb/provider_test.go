package adb

import (
	"archive/zip"
	"encoding/binary"
	"os"
	"path/filepath"
	"testing"
)

// buildTestAXML constructs a minimal valid Android binary XML manifest with an optional service.
func buildTestAXML(pkg, verName string, verCode int, svcName string, exported, enabled bool, action, metaLabel, metaDialect string) []byte {
	stringsList := []string{}
	idxOf := map[string]uint32{}
	add := func(s string) uint32 {
		if i, ok := idxOf[s]; ok {
			return i
		}
		i := uint32(len(stringsList))
		idxOf[s] = i
		stringsList = append(stringsList, s)
		return i
	}
	ns := add(androidManifestNS)
	add("manifest")
	add("package")
	add(pkg)
	add("versionName")
	add(verName)
	add("versionCode")
	add("application")
	add("service")
	add("name")
	add("exported")
	add("enabled")
	add("intent-filter")
	add("action")
	add("meta-data")
	add("value")
	if svcName != "" {
		add(svcName)
	}
	if action != "" {
		add(action)
	}
	if metaLabel != "" {
		add(ProviderMetaLabel)
		add(metaLabel)
	}
	if metaDialect != "" {
		add(ProviderMetaDialect)
		add(metaDialect)
	}

	// Build UTF-8 string pool (flags = 0x100).
	var offsets []byte
	var data []byte
	for _, s := range stringsList {
		off := uint32(len(data))
		var b [4]byte
		binary.LittleEndian.PutUint32(b[:], off)
		offsets = append(offsets, b[:]...)
		utf16Len := len([]rune(s))
		data = append(data, byte(utf16Len), byte(len(s)))
		data = append(data, s...)
		data = append(data, 0)
	}
	for len(data)%4 != 0 {
		data = append(data, 0)
	}
	poolHeaderSize := 28
	stringsStart := poolHeaderSize + len(offsets)
	poolSize := stringsStart + len(data)
	pool := make([]byte, poolSize)
	binary.LittleEndian.PutUint16(pool[0:], 1) // RES_STRING_POOL_TYPE
	binary.LittleEndian.PutUint16(pool[2:], uint16(poolHeaderSize))
	binary.LittleEndian.PutUint32(pool[4:], uint32(poolSize))
	binary.LittleEndian.PutUint32(pool[8:], uint32(len(stringsList)))
	binary.LittleEndian.PutUint32(pool[16:], 0x100) // UTF-8
	binary.LittleEndian.PutUint32(pool[20:], uint32(stringsStart))
	copy(pool[poolHeaderSize:], offsets)
	copy(pool[stringsStart:], data)

	const none = uint32(0xffffffff)
	type attr struct {
		ns, name, raw uint32
		kind          byte
		val           uint32
	}
	startEl := func(tag string, attrs []attr) []byte {
		sz := 36 + len(attrs)*20
		buf := make([]byte, sz)
		binary.LittleEndian.PutUint16(buf[0:], 0x102)
		binary.LittleEndian.PutUint16(buf[2:], 16)
		binary.LittleEndian.PutUint32(buf[4:], uint32(sz))
		binary.LittleEndian.PutUint32(buf[16:], none)
		binary.LittleEndian.PutUint32(buf[20:], add(tag))
		binary.LittleEndian.PutUint16(buf[24:], 20) // attr start relative to +16
		binary.LittleEndian.PutUint16(buf[26:], 20) // stride
		binary.LittleEndian.PutUint16(buf[28:], uint16(len(attrs)))
		for i, a := range attrs {
			o := 36 + i*20
			binary.LittleEndian.PutUint32(buf[o:], a.ns)
			binary.LittleEndian.PutUint32(buf[o+4:], a.name)
			binary.LittleEndian.PutUint32(buf[o+8:], a.raw)
			binary.LittleEndian.PutUint16(buf[o+12:], 8)
			buf[o+15] = a.kind
			binary.LittleEndian.PutUint32(buf[o+16:], a.val)
		}
		return buf
	}
	endEl := func(tag string) []byte {
		buf := make([]byte, 24)
		binary.LittleEndian.PutUint16(buf[0:], 0x103)
		binary.LittleEndian.PutUint16(buf[2:], 16)
		binary.LittleEndian.PutUint32(buf[4:], 24)
		binary.LittleEndian.PutUint32(buf[16:], none)
		binary.LittleEndian.PutUint32(buf[20:], add(tag))
		return buf
	}
	boolVal := func(b bool) uint32 {
		if b {
			return 0xffffffff
		}
		return 0
	}

	var body []byte
	body = append(body, pool...)
	body = append(body, startEl("manifest", []attr{
		{none, add("package"), add(pkg), 3, add(pkg)},
		{ns, add("versionName"), add(verName), 3, add(verName)},
		{ns, add("versionCode"), none, 0x10, uint32(verCode)},
	})...)
	body = append(body, startEl("application", nil)...)
	if svcName != "" {
		body = append(body, startEl("service", []attr{
			{ns, add("name"), add(svcName), 3, add(svcName)},
			{ns, add("exported"), none, 0x12, boolVal(exported)},
			{ns, add("enabled"), none, 0x12, boolVal(enabled)},
		})...)
		if action != "" {
			body = append(body, startEl("intent-filter", nil)...)
			body = append(body, startEl("action", []attr{
				{ns, add("name"), add(action), 3, add(action)},
			})...)
			body = append(body, endEl("action")...)
			body = append(body, endEl("intent-filter")...)
		}
		if metaLabel != "" {
			body = append(body, startEl("meta-data", []attr{
				{ns, add("name"), add(ProviderMetaLabel), 3, add(ProviderMetaLabel)},
				{ns, add("value"), add(metaLabel), 3, add(metaLabel)},
			})...)
			body = append(body, endEl("meta-data")...)
		}
		if metaDialect != "" {
			body = append(body, startEl("meta-data", []attr{
				{ns, add("name"), add(ProviderMetaDialect), 3, add(ProviderMetaDialect)},
				{ns, add("value"), add(metaDialect), 3, add(metaDialect)},
			})...)
			body = append(body, endEl("meta-data")...)
		}
		body = append(body, endEl("service")...)
	}
	body = append(body, endEl("application")...)
	body = append(body, endEl("manifest")...)

	doc := make([]byte, 8+len(body))
	binary.LittleEndian.PutUint16(doc[0:], 3)
	binary.LittleEndian.PutUint16(doc[2:], 8)
	binary.LittleEndian.PutUint32(doc[4:], uint32(len(doc)))
	copy(doc[8:], body)
	return doc
}

func writeTestAPK(t *testing.T, manifest []byte) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "plugin.apk")
	f, err := os.Create(p)
	if err != nil {
		t.Fatal(err)
	}
	zw := zip.NewWriter(f)
	w, err := zw.Create("AndroidManifest.xml")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := w.Write(manifest); err != nil {
		t.Fatal(err)
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	if err := f.Close(); err != nil {
		t.Fatal(err)
	}
	return p
}

func TestInspectProviderAPK(t *testing.T) {
	apkPath := writeTestAPK(t, buildTestAXML(
		"com.example.provider", "1.0.0", 2,
		".MediaProviderService", true, true,
		MediaProviderAction, "Demo Source", "tvcore-1",
	))
	info, err := InspectProviderAPK(apkPath)
	if err != nil {
		t.Fatalf("unexpected err: %v", err)
	}
	if info.Package != "com.example.provider" || info.VersionCode != 2 || info.ServiceName != "com.example.provider.MediaProviderService" ||
		info.Label != "Demo Source" || info.Dialect != "tvcore-1" {
		t.Fatalf("unexpected info: %+v", info)
	}

	// Non-exported service must be rejected.
	unexported := writeTestAPK(t, buildTestAXML(
		"com.example.priv", "1.0.0", 1,
		".Svc", false, true, MediaProviderAction, "", "",
	))
	if _, err := InspectProviderAPK(unexported); err == nil {
		t.Fatal("accepted unexported provider service")
	}

	// Disabled service must be rejected.
	disabled := writeTestAPK(t, buildTestAXML(
		"com.example.off", "1.0.0", 1,
		".Svc", true, false, MediaProviderAction, "", "",
	))
	if _, err := InspectProviderAPK(disabled); err == nil {
		t.Fatal("accepted disabled provider service")
	}

	// Missing MEDIA_PROVIDER action must be rejected.
	wrongAction := writeTestAPK(t, buildTestAXML(
		"com.example.other", "1.0.0", 1,
		".Svc", true, true, "android.intent.action.VIEW", "", "",
	))
	if _, err := InspectProviderAPK(wrongAction); err == nil {
		t.Fatal("accepted service without MEDIA_PROVIDER action")
	}

	// Reserved packages must be refused by IsReservedAppPackage.
	for _, pkg := range []string{"", "com.abplayer.vr", "com.abplayer.xr"} {
		if !IsReservedAppPackage(pkg) {
			t.Fatalf("expected %q to be reserved", pkg)
		}
	}
	if IsReservedAppPackage("com.example.provider") {
		t.Fatal("third-party package should not be reserved")
	}
}

func TestParseQueryServices(t *testing.T) {
	if got := parseQueryServices("No services found\n"); len(got) != 0 {
		t.Fatalf("expected empty, got %+v", got)
	}
	sample := `2 services found:
  Service #0:
    priority=0
    ServiceInfo:
      name=com.example.provider.MediaProviderService
      packageName=com.example.provider
      labelRes=0x0 nonLocalizedLabel=Example Source icon=0x0 banner=0x0
      enabled=true exported=true directBootAware=false
      metaData=Bundle[{com.abplayer.provider.label=Demo 源, com.abplayer.provider.dialect=tvcore-1}]
      ApplicationInfo:
        packageName=com.example.provider
  Service #1:
    ServiceInfo:
      name=com.abplayer.vr.SelfService
      packageName=com.abplayer.vr
      enabled=true exported=true
`
	got := parseQueryServices(sample)
	if len(got) != 1 {
		t.Fatalf("expected 1 provider, got %+v", got)
	}
	if got[0].Package != "com.example.provider" || got[0].Label != "Demo 源" || got[0].Dialect != "tvcore-1" {
		t.Fatalf("unexpected provider: %+v", got[0])
	}
}

func TestParseQueryAuthActivities(t *testing.T) {
	if got := parseQueryAuthActivities("No activities found\n"); len(got) != 0 {
		t.Fatalf("expected empty, got %+v", got)
	}
	sample := `3 activities found:
  Activity #0:
    ActivityInfo:
      name=com.example.provider.WebLoginActivity
      packageName=com.example.provider
      enabled=true exported=true launchMode=1
      ApplicationInfo:
        packageName=com.example.provider
  Activity #1:
    ActivityInfo:
      name=com.example.hidden.HiddenActivity
      packageName=com.example.hidden
      enabled=true exported=false
  Activity #2:
    ActivityInfo:
      name=com.abplayer.vr.SelfActivity
      packageName=com.abplayer.vr
      enabled=true exported=true
`
	got := parseQueryAuthActivities(sample)
	if len(got) != 1 || got["com.example.provider"] != "com.example.provider.WebLoginActivity" {
		t.Fatalf("unexpected auth activities: %+v", got)
	}
}

func TestParseRelayReadyPort(t *testing.T) {
	logs := `
12-18 14:00:01.000  100  100 I ABPProviderRelay: ready nonce=old11111 port=40001
12-18 14:00:02.000  100  100 I ABPProviderRelay: ready nonce=deadbeef port=80
12-18 14:00:03.000  100  100 I ABPProviderRelay: ready nonce=deadbeef port=45123
`
	if _, ok := parseRelayReadyPort(logs, "missing"); ok {
		t.Fatal("expected miss")
	}
	p, ok := parseRelayReadyPort(logs, "deadbeef")
	if !ok || p != 45123 {
		t.Fatalf("want 45123, got %d (%v)", p, ok)
	}
}
