package embedded

import (
	"archive/zip"
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func buildTestZip(t *testing.T, files map[string]string) []byte {
	t.Helper()
	var buf bytes.Buffer
	zw := zip.NewWriter(&buf)
	for name, body := range files {
		w, err := zw.Create(name)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := w.Write([]byte(body)); err != nil {
			t.Fatal(err)
		}
	}
	if err := zw.Close(); err != nil {
		t.Fatal(err)
	}
	return buf.Bytes()
}

func TestExtractServicePreservesUserData(t *testing.T) {
	dir := t.TempDir()
	// Pre-existing user database must survive extraction/upgrade untouched.
	dataDir := filepath.Join(dir, "data")
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		t.Fatal(err)
	}
	userDB := filepath.Join(dataDir, "library.db")
	if err := os.WriteFile(userDB, []byte("USER-DATA-KEEP"), 0o644); err != nil {
		t.Fatal(err)
	}

	z := buildTestZip(t, map[string]string{
		"run.py":          "print('ok')",
		"app/__init__.py": "__version__ = '1.13.1'",
		"data/library.db": "SHOULD-NOT-OVERWRITE",
	})

	extracted, err := ExtractService(z, dir)
	if err != nil || !extracted {
		t.Fatalf("first ExtractService failed: extracted=%v err=%v", extracted, err)
	}
	// Second call with identical zip should be a fast stamp no-op.
	extracted2, err := ExtractService(z, dir)
	if err != nil || extracted2 {
		t.Fatalf("second ExtractService should skip: extracted=%v err=%v", extracted2, err)
	}
	gotRun, err := os.ReadFile(filepath.Join(dir, "run.py"))
	if err != nil || string(gotRun) != "print('ok')" {
		t.Fatalf("run.py mismatch: %q, %v", string(gotRun), err)
	}
	gotDB, err := os.ReadFile(userDB)
	if err != nil || string(gotDB) != "USER-DATA-KEEP" {
		t.Fatalf("user library.db was modified: %q", string(gotDB))
	}
}

func TestEmbeddedBundleAssetsExtractWhenEnabled(t *testing.T) {
	if !HasServices() && !HasUV() {
		t.Skip("built without -tags embed_bundle")
	}
	if !HasServices() || !HasUV() || !HasPython() || !HasAvmWheels() || !HasSpatialVendor() {
		t.Fatalf("incomplete embed bundle: services=%v uv=%v python=%v wheels=%v vendor=%v", HasServices(), HasUV(), HasPython(), HasAvmWheels(), HasSpatialVendor())
	}
	root := t.TempDir()
	spDir := filepath.Join(root, "spatial")
	avmDir := filepath.Join(root, "avm")
	uvPath := filepath.Join(root, "uv", "uv.exe")

	if ok, err := ExtractService(SpatialZip, spDir); err != nil || !ok {
		t.Fatalf("extract embedded spatial failed: ok=%v err=%v", ok, err)
	}
	if _, err := os.Stat(filepath.Join(spDir, "pyproject.toml")); err != nil {
		t.Fatalf("embedded spatial missing pyproject.toml: %v", err)
	}
	if ok, err := ExtractService(AvmZip, avmDir); err != nil || !ok {
		t.Fatalf("extract embedded avm failed: ok=%v err=%v", ok, err)
	}
	if _, err := os.Stat(filepath.Join(avmDir, "run.py")); err != nil {
		t.Fatalf("embedded avm missing run.py: %v", err)
	}
	if _, err := os.Stat(filepath.Join(avmDir, "web_dist", "index.html")); err != nil {
		t.Fatalf("embedded avm missing web_dist/index.html: %v", err)
	}
	if ver, code := AvmVersion(); ver == "" || code <= 0 {
		t.Fatalf("embedded avm missing version metadata: ver=%q code=%d", ver, code)
	}
	if ok, err := ExtractUV(uvPath); err != nil || !ok {
		t.Fatalf("extract embedded uv failed: ok=%v err=%v", ok, err)
	}
	info, err := os.Stat(uvPath)
	if err != nil || info.Size() < 5<<20 {
		t.Fatalf("extracted uv.exe invalid: err=%v info=%v", err, info)
	}
	pyDir := filepath.Join(root, "python")
	if ok, err := ExtractPython(pyDir); err != nil || !ok {
		t.Fatalf("extract embedded python failed: ok=%v err=%v", ok, err)
	}
	if _, err := os.Stat(filepath.Join(pyDir, "python.exe")); err != nil {
		t.Fatalf("embedded python missing python.exe: %v", err)
	}
	wheelsDir := filepath.Join(root, "avm-wheels")
	if ok, err := ExtractAvmWheels(wheelsDir); err != nil || !ok {
		t.Fatalf("extract embedded avm wheels failed: ok=%v err=%v", ok, err)
	}
	vendorDir := filepath.Join(root, "spatial-vendor")
	if ok, err := ExtractSpatialVendor(vendorDir); err != nil || !ok {
		t.Fatalf("extract embedded spatial vendor failed: ok=%v err=%v", ok, err)
	}
	if _, err := os.Stat(filepath.Join(vendorDir, "NOTICE.txt")); err != nil {
		t.Fatalf("embedded spatial vendor missing NOTICE.txt: %v", err)
	}
}

func TestVerifyBundleRequiresCompleteBundleAndFreshRoot(t *testing.T) {
	t.Chdir(t.TempDir())
	avm, sp, uv, ff, adb, py, wheels, vendor := AvmZip, SpatialZip, UVZip, FFmpegZip, ADBZip, PythonZip, AvmWheelsZip, SpatialVendorZip
	t.Cleanup(func() {
		AvmZip, SpatialZip, UVZip, FFmpegZip, ADBZip = avm, sp, uv, ff, adb
		PythonZip, AvmWheelsZip, SpatialVendorZip = py, wheels, vendor
	})
	FFmpegZip = buildTestZip(t, map[string]string{"ffmpeg.exe": "ff"})
	AvmZip = buildTestZip(t, map[string]string{"run.py": "avm"})
	SpatialZip = buildTestZip(t, map[string]string{"spatial_3d_server/app.py": "spatial"})
	PythonZip = buildTestZip(t, map[string]string{"python.exe": "py"})
	AvmWheelsZip = buildTestZip(t, map[string]string{"fastapi.whl": "whl"})
	SpatialVendorZip = buildTestZip(t, map[string]string{"NOTICE.txt": "notice"})
	UVZip = nil
	if VerifyBundle() == nil {
		t.Fatal("missing uv was accepted")
	}
	UVZip = buildTestZip(t, map[string]string{"bin/uv.exe": "uv"})
	ADBZip = nil
	if VerifyBundle() == nil {
		t.Fatal("missing adb was accepted")
	}
	ADBZip = buildTestZip(t, map[string]string{"adb.exe": "adb"})
	PythonZip = nil
	if VerifyBundle() == nil {
		t.Fatal("missing python was accepted")
	}
	PythonZip = buildTestZip(t, map[string]string{"python.exe": "py"})
	if err := VerifyBundle(); err != nil {
		t.Fatal(err)
	}
	for name, want := range map[string]string{
		"avm/run.py":                "avm",
		"spatial/spatial_3d_server/app.py": "spatial",
		"uv.exe":                    "uv",
		"adb/adb.exe":               "adb",
		"python/python.exe":         "py",
		"avm-wheels/fastapi.whl":    "whl",
		"spatial-vendor/NOTICE.txt": "notice",
	} {
		got, err := os.ReadFile(name)
		if err != nil || string(got) != want {
			t.Fatalf("%s: %q, %v", name, got, err)
		}
	}
	if VerifyBundle() == nil {
		t.Fatal("refused to protect nonempty directory")
	}
}

func TestAvmVersionReading(t *testing.T) {
	z := buildTestZip(t, map[string]string{
		"app/__init__.py": "__version__ = \"1.13.3\"\n__version_code__ = 1013003\n",
	})
	if ver, code := avmVersionFromZip(z); ver != "1.13.3" || code != 1013003 {
		t.Fatalf("unexpected zip version: ver=%q code=%d", ver, code)
	}
	if ver, code := avmVersionFromZip(buildTestZip(t, map[string]string{"run.py": "pass"})); ver != "" || code != 0 {
		t.Fatalf("missing __init__.py should return zero version: ver=%q code=%d", ver, code)
	}

	avmOrig := AvmZip
	AvmZip = nil
	t.Cleanup(func() { AvmZip = avmOrig })
	dir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(dir, "app"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "app", "__init__.py"), []byte("__version__ = '1.14.0'\n__version_code__ = 1014000\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if ver, code := ReadAvmVersion(dir); ver != "1.14.0" || code != 1014000 {
		t.Fatalf("unexpected source version: ver=%q code=%d", ver, code)
	}
}
