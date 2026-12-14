package embedded

import (
	"archive/zip"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
)

const bundleStampFile = ".abp_bundle_stamp"

var (
	reAvmVersion     = regexp.MustCompile(`(?m)^__version__\s*=\s*["']([^"']+)["']`)
	reAvmVersionCode = regexp.MustCompile(`(?m)^__version_code__\s*=\s*(\d+)`)
)

// AvmVersion reads the version and numeric versionCode from the embedded AVM archive.
func AvmVersion() (string, int) {
	return avmVersionFromZip(AvmZip)
}

// ReadAvmVersion returns the embedded AVM version when present, falling back to
// a source checkout's app/__init__.py for unbundled development runs.
func ReadAvmVersion(avmDir string) (string, int) {
	if ver, code := AvmVersion(); code > 0 {
		return ver, code
	}
	if strings.TrimSpace(avmDir) == "" {
		return "", 0
	}
	data, err := os.ReadFile(filepath.Join(avmDir, "app", "__init__.py"))
	if err != nil {
		return "", 0
	}
	return parseAvmInit(data)
}

func avmVersionFromZip(zipBytes []byte) (string, int) {
	if len(zipBytes) == 0 {
		return "", 0
	}
	zr, err := zip.NewReader(bytes.NewReader(zipBytes), int64(len(zipBytes)))
	if err != nil {
		return "", 0
	}
	for _, f := range zr.File {
		if filepath.ToSlash(filepath.Clean(f.Name)) != "app/__init__.py" {
			continue
		}
		rc, err := f.Open()
		if err != nil {
			return "", 0
		}
		data, err := io.ReadAll(io.LimitReader(rc, 64<<10))
		rc.Close()
		if err != nil {
			return "", 0
		}
		return parseAvmInit(data)
	}
	return "", 0
}

func parseAvmInit(data []byte) (string, int) {
	cm := reAvmVersionCode.FindSubmatch(data)
	if len(cm) != 2 {
		return "", 0
	}
	code, err := strconv.Atoi(string(cm[1]))
	if err != nil || code <= 0 {
		return "", 0
	}
	ver := ""
	if vm := reAvmVersion.FindSubmatch(data); len(vm) == 2 {
		ver = strings.TrimSpace(string(vm[1]))
	}
	return ver, code
}

// HasServices reports whether clean service archives were embedded at build time.
func HasServices() bool {
	return len(SpatialZip) > 0 && len(AvmZip) > 0
}

// HasUV reports whether standalone uv.exe was embedded at build time.
func HasUV() bool {
	return len(UVZip) > 0
}

// HasPython reports whether a standalone Python 3.11 runtime was embedded at build time.
func HasPython() bool {
	return len(PythonZip) > 0
}

// HasAvmWheels reports whether offline AVM wheel packages were embedded at build time.
func HasAvmWheels() bool {
	return len(AvmWheelsZip) > 0
}

// HasSpatialVendor reports whether Spatial vendor sources and GitHub weights were embedded at build time.
func HasSpatialVendor() bool {
	return len(SpatialVendorZip) > 0
}

// VerifyBundle exercises the shipped executable's own extractor in the
// release gate's empty working directory. No user config or service startup.
func VerifyBundle() error {
	if !HasServices() || !HasUV() || !HasPython() || !HasAvmWheels() || !HasSpatialVendor() || len(FFmpegZip) == 0 || len(ADBZip) == 0 {
		return errors.New("embedded: incomplete release bundle")
	}
	root, err := os.Getwd()
	if err != nil {
		return err
	}
	entries, err := os.ReadDir(root)
	if err != nil {
		return err
	}
	if len(entries) != 0 {
		return errors.New("embedded: verification requires an empty working directory")
	}
	if _, err := ExtractService(AvmZip, filepath.Join(root, "avm")); err != nil {
		return err
	}
	if _, err := ExtractService(SpatialZip, filepath.Join(root, "spatial")); err != nil {
		return err
	}
	if _, err := ExtractService(FFmpegZip, filepath.Join(root, "ffmpeg")); err != nil {
		return err
	}
	if err := ExtractADB(filepath.Join(root, "adb")); err != nil {
		return err
	}
	if _, err := ExtractPython(filepath.Join(root, "python")); err != nil {
		return err
	}
	if _, err := ExtractAvmWheels(filepath.Join(root, "avm-wheels")); err != nil {
		return err
	}
	if _, err := ExtractSpatialVendor(filepath.Join(root, "spatial-vendor")); err != nil {
		return err
	}
	_, err = ExtractUV(filepath.Join(root, "uv.exe"))
	return err
}

// ExtractService safely unpacks an embedded service zip into destDir if not already up-to-date.
// Preserves user runtime directories (data/, cache/, models/, vendor/, .venv*) across upgrades.
func ExtractService(zipBytes []byte, destDir string) (bool, error) {
	return extractBundle(zipBytes, destDir, false)
}

func ExtractPython(destDir string) (bool, error) {
	return extractBundle(PythonZip, destDir, false)
}

func ExtractAvmWheels(destDir string) (bool, error) {
	return extractBundle(AvmWheelsZip, destDir, false)
}

func ExtractSpatialVendor(destDir string) (bool, error) {
	return extractBundle(SpatialVendorZip, destDir, false)
}

// A running ADB server can keep its executable locked across desktop upgrades.
func ADBFolder() string {
	return "adb-" + shortHash(ADBZip)
}

func ExtractADB(destDir string) error {
	_, err := extractBundle(ADBZip, destDir, true)
	return err
}

func extractBundle(zipBytes []byte, destDir string, verifyFiles bool) (bool, error) {
	if len(zipBytes) == 0 {
		return false, nil
	}
	want := shortHash(zipBytes)
	stampPath := filepath.Join(destDir, bundleStampFile)
	if cur, err := os.ReadFile(stampPath); !verifyFiles && err == nil && strings.TrimSpace(string(cur)) == want {
		return false, nil
	}
	if err := os.MkdirAll(destDir, 0o755); err != nil {
		return false, err
	}

	zr, err := zip.NewReader(bytes.NewReader(zipBytes), int64(len(zipBytes)))
	if err != nil {
		return false, err
	}

	cleanRoot := filepath.Clean(destDir)
	for _, f := range zr.File {
		rel := filepath.Clean(filepath.FromSlash(f.Name))
		if rel == "." || strings.HasPrefix(rel, "..") || filepath.IsAbs(rel) {
			return false, errors.New("embedded: invalid zip entry path: " + f.Name)
		}
		// Never overwrite user runtime folders if accidentally present.
		firstSeg := strings.ToLower(strings.Split(filepath.ToSlash(rel), "/")[0])
		if firstSeg == "data" || firstSeg == "cache" || firstSeg == "models" || firstSeg == "vendor" ||
			firstSeg == ".venv" || firstSeg == ".venv-subtitles" {
			continue
		}

		dst := filepath.Join(cleanRoot, rel)
		if !strings.HasPrefix(filepath.Clean(dst), cleanRoot+string(os.PathSeparator)) && filepath.Clean(dst) != cleanRoot {
			return false, errors.New("embedded: zip path traversal rejected")
		}
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(dst, 0o755); err != nil {
				return false, err
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
			return false, err
		}
		if verifyFiles {
			// Repair missing or changed files even with a valid stamp. Leave a
			// matching executable alone when the ADB daemon is already running.
			entry, err := f.Open()
			if err != nil {
				return false, err
			}
			data, err := io.ReadAll(entry)
			entry.Close()
			if err != nil {
				return false, err
			}
			if previous, err := os.ReadFile(dst); err == nil && bytes.Equal(previous, data) {
				continue
			}
			tmp := dst + ".part"
			if err := os.WriteFile(tmp, data, 0o755); err != nil {
				return false, err
			}
			if err := os.Rename(tmp, dst); err != nil {
				return false, err
			}
		} else if err := writeZipEntry(f, dst); err != nil {
			return false, err
		}
	}

	if err := os.WriteFile(stampPath, []byte(want), 0o644); err != nil {
		return false, err
	}
	return true, nil
}

// ExtractUV unpacks the embedded standalone uv.exe into destPath if missing or updated.
func ExtractUV(destPath string) (bool, error) {
	if len(UVZip) == 0 {
		return false, nil
	}
	want := shortHash(UVZip)
	stampPath := destPath + ".stamp"
	if info, err := os.Stat(destPath); err == nil && info.Size() > 1<<20 {
		if cur, rerr := os.ReadFile(stampPath); rerr == nil && strings.TrimSpace(string(cur)) == want {
			return false, nil
		}
	}
	if err := os.MkdirAll(filepath.Dir(destPath), 0o755); err != nil {
		return false, err
	}

	zr, err := zip.NewReader(bytes.NewReader(UVZip), int64(len(UVZip)))
	if err != nil {
		return false, err
	}
	for _, f := range zr.File {
		if strings.EqualFold(filepath.Base(f.Name), "uv.exe") {
			tmp := destPath + ".part"
			if err := writeZipEntry(f, tmp); err != nil {
				return false, err
			}
			if err := os.Rename(tmp, destPath); err != nil {
				return false, err
			}
			_ = os.WriteFile(stampPath, []byte(want), 0o644)
			return true, nil
		}
	}
	return false, errors.New("embedded: uv.exe not found inside uv.zip")
}

func writeZipEntry(f *zip.File, dst string) error {
	rc, err := f.Open()
	if err != nil {
		return err
	}
	defer rc.Close()
	out, err := os.OpenFile(dst, os.O_CREATE|os.O_TRUNC|os.O_WRONLY, 0o755)
	if err != nil {
		return err
	}
	_, copyErr := io.Copy(out, rc)
	closeErr := out.Close()
	if copyErr != nil {
		return copyErr
	}
	return closeErr
}

func shortHash(b []byte) string {
	s := sha256.Sum256(b)
	return hex.EncodeToString(s[:12])
}
