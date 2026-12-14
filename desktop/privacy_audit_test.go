package main

import (
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
)

// TestRepositoryPrivacyHygiene verifies that no personal LAN IPs, local user paths,
// or real credentials/tokens exist anywhere in committed source files.
func TestRepositoryPrivacyHygiene(t *testing.T) {
	forbiddenPatterns := []*regexp.Regexp{
		regexp.MustCompile(`192\.168\.1\.57`),
		regexp.MustCompile(`(?i)[A-Z]:[\\/]+Users[\\/]+[A-Z0-9_.-]+[\\/]`),
		regexp.MustCompile(`ghp_[A-Za-z0-9]{20,}`),
		regexp.MustCompile(`github_pat_[A-Za-z0-9_]{20,}`),
	}

	if root, err := filepath.Abs("../.."); err == nil && filepath.Dir(root) != root {
		for _, path := range []string{root, filepath.ToSlash(root)} {
			forbiddenPatterns = append(forbiddenPatterns, regexp.MustCompile("(?i)"+regexp.QuoteMeta(path)))
		}
	}
	err := filepath.WalkDir(".", func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			name := d.Name()
			if name == ".git" || name == "dist" || name == "build" || name == "snapshots" || name == "node_modules" {
				return filepath.SkipDir
			}
			// Runtime data/cache/venv directories must never appear in exported services/
			if strings.HasPrefix(filepath.ToSlash(path), "services/") &&
				(name == "data" || name == "cache" || name == ".venv" || name == ".venv-subtitles" || name == "models" || name == "vendor") {
				t.Errorf("privacy audit failed: runtime dir %s must not be present in clean services export", path)
				return filepath.SkipDir
			}
			return nil
		}
		base := filepath.Base(path)
		if base == "privacy_audit_test.go" || base == "export_clean_services.py" {
			return nil
		}
		ext := strings.ToLower(filepath.Ext(path))
		if ext == ".db" || ext == ".sqlite3" || ext == ".cookies" || strings.EqualFold(base, "cookies.txt") {
			t.Errorf("privacy audit failed: forbidden runtime/secret file %s", path)
			return nil
		}
		if ext != ".go" && ext != ".py" && ext != ".md" && ext != ".json" && ext != ".yml" && ext != ".yaml" && ext != ".toml" && ext != ".cmd" && ext != ".ps1" && base != ".gitignore" {
			return nil
		}
		raw, rerr := os.ReadFile(path)
		if rerr != nil {
			return rerr
		}
		text := string(raw)
		for _, re := range forbiddenPatterns {
			if m := re.FindString(text); m != "" {
				t.Errorf("privacy audit failed in %s: matched forbidden pattern %q", path, m)
			}
		}
		return nil
	})
	if err != nil {
		t.Fatalf("WalkDir failed: %v", err)
	}
}
