package apk

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"ab-player-desktop/internal/config"
	"github.com/avast/apkverifier"
)

// ReleaseCertSHA256 comes exclusively from the desktop build. The downloaded
// manifest must never be allowed to choose the trusted signing key.
var ReleaseCertSHA256 string

var repoFormat = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_][A-Za-z0-9_.-]*$`)
var apkName = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_+.-]*\.apk$`)
var exeName = regexp.MustCompile(`^[a-zA-Z0-9][a-zA-Z0-9_+.-]*\.exe$`)

type ReleaseAsset struct {
	Name        string `json:"filename"`
	Version     string `json:"version"`
	VersionCode int    `json:"versionCode"`
	SHA256      string `json:"sha256"`
	Size        int64  `json:"size,omitempty"`
}

// ReleaseInfo summarizes the latest GitHub Release for Quest APK and desktop EXE.
type ReleaseInfo struct {
	Repo         string
	TagName      string
	HTMLURL      string
	APKAsset     *ReleaseAsset
	DesktopAsset *ReleaseAsset
}

func (r *ReleaseInfo) NewerThan(code int) bool {
	return r != nil && r.APKAsset != nil && r.APKAsset.VersionCode > code
}

func (r *ReleaseInfo) DesktopNewerThan(code int) bool {
	return r != nil && r.DesktopAsset != nil && code > 0 && r.DesktopAsset.VersionCode > code
}

// LocalAPK describes a local built or downloaded APK ready for ADB installation.
type LocalAPK struct {
	Path     string
	Name     string
	Size     int64
	ModTime  time.Time
	Adjacent bool // true when found beside the running ABPlayer-Desktop executable
}

type Updater struct {
	HTTP    *http.Client
	origin  string
	certPin string
	signer  func(string) (string, error)
}

func NewUpdater() *Updater {
	tr := http.DefaultTransport.(*http.Transport).Clone()
	tr.TLSHandshakeTimeout = 15 * time.Second
	tr.ResponseHeaderTimeout = 30 * time.Second
	return &Updater{HTTP: &http.Client{Transport: tr, Timeout: 30 * time.Minute, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		if len(via) >= 10 || (via[0].URL.Scheme == "https" && req.URL.Scheme != "https") {
			return errors.New("更新重定向无效")
		}
		return nil
	}}, origin: "https://github.com", certPin: ReleaseCertSHA256, signer: verifiedSigner}
}

func verifiedSigner(path string) (string, error) {
	res, err := apkverifier.Verify(path, nil)
	if err != nil {
		return "", fmt.Errorf("APK 签名验证失败: %w", err)
	}
	if res.SigningSchemeId < 2 || len(res.SignerCerts) != 1 || len(res.SignerCerts[0]) == 0 {
		return "", errors.New("APK 需要一个有效的 v2 或更高版本签名")
	}
	return fmt.Sprintf("%x", sha256.Sum256(res.SignerCerts[0][0].Raw)), nil
}

func validDigest(s string) bool {
	b, err := hex.DecodeString(s)
	return err == nil && len(b) == sha256.Size
}

func (u *Updater) get(ctx context.Context, repo, filename string) (*http.Response, error) {
	if !repoFormat.MatchString(repo) {
		return nil, errors.New("GitHub 仓库格式需为 owner/repo")
	}
	req, err := http.NewRequestWithContext(ctx, "GET", u.origin+"/"+repo+"/releases/latest/download/"+filename, nil)
	if err != nil {
		return nil, err
	}
	resp, err := u.HTTP.Do(req)
	if err != nil {
		return nil, err
	}
	if resp.StatusCode != http.StatusOK {
		resp.Body.Close()
		return nil, fmt.Errorf("获取 %s 失败 HTTP %d", filename, resp.StatusCode)
	}
	return resp, nil
}

func (u *Updater) FetchLatest(ctx context.Context, repo string) (*ReleaseInfo, error) {
	repo = config.ReleaseRepo(repo)
	ctx, cancel := context.WithTimeout(ctx, 20*time.Second)
	defer cancel()
	resp, err := u.get(ctx, repo, "latest.json")
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	var manifest struct {
		APK ReleaseAsset  `json:"apk"`
		AVM *ReleaseAsset `json:"avm"`
	}
	const limit = 64 << 10
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil {
		return nil, err
	}
	if len(data) > limit || json.Unmarshal(data, &manifest) != nil {
		return nil, errors.New("latest.json 格式错误")
	}
	a := manifest.APK
	if !apkName.MatchString(a.Name) || !filepath.IsLocal(a.Name) || !validDigest(a.SHA256) || strings.TrimSpace(a.Version) == "" || a.VersionCode <= 0 {
		return nil, errors.New("latest.json 中的 APK 条目无效")
	}
	var desktop *ReleaseAsset
	if manifest.AVM != nil {
		d := *manifest.AVM
		if !exeName.MatchString(d.Name) || !filepath.IsLocal(d.Name) || !validDigest(d.SHA256) || strings.TrimSpace(d.Version) == "" || d.VersionCode <= 0 {
			return nil, errors.New("latest.json 中的桌面端条目无效")
		}
		desktop = &d
	}
	return &ReleaseInfo{Repo: repo, TagName: a.Version, HTMLURL: u.origin + "/" + repo + "/releases/latest", APKAsset: &a, DesktopAsset: desktop}, nil
}

func (u *Updater) DownloadReleaseAPK(ctx context.Context, rel *ReleaseInfo, destDir string, progress func(int64, int64, float64)) (string, error) {
	if rel == nil || rel.APKAsset == nil || !apkName.MatchString(rel.APKAsset.Name) || !filepath.IsLocal(rel.APKAsset.Name) {
		return "", errors.New("无效的 APK 文件名")
	}
	if !validDigest(u.certPin) {
		return "", errors.New("此桌面包未配置正式 APK 签名证书指纹")
	}
	a := rel.APKAsset
	resp, err := u.get(ctx, rel.Repo, a.Name)
	if err != nil {
		return "", err
	}
	defer resp.Body.Close()
	if err = os.MkdirAll(destDir, 0755); err != nil {
		return "", err
	}
	f, err := os.CreateTemp(destDir, "*.apk.part")
	if err != nil {
		return "", err
	}
	defer func() { f.Close(); os.Remove(f.Name()) }()
	h := sha256.New()
	total := resp.ContentLength
	if total < 0 {
		total = a.Size
	}
	started, last := time.Now(), time.Time{}
	var n int64
	buf := make([]byte, 64*1024)
	out := io.MultiWriter(f, h)
	for {
		got, readErr := resp.Body.Read(buf)
		if got > 0 {
			n += int64(got)
			if n > 2<<30 {
				return "", errors.New("APK 文件过大")
			}
			if _, err = out.Write(buf[:got]); err != nil {
				return "", err
			}
			if progress != nil && time.Since(last) > 120*time.Millisecond {
				progress(n, total, float64(n)/time.Since(started).Seconds())
				last = time.Now()
			}
		}
		if readErr == io.EOF {
			break
		}
		if readErr != nil {
			return "", readErr
		}
	}
	if err = f.Close(); err != nil {
		return "", err
	}
	if !strings.EqualFold(a.SHA256, hex.EncodeToString(h.Sum(nil))) {
		return "", errors.New("APK SHA256 不匹配")
	}
	cert, err := u.signer(f.Name())
	if err != nil {
		return "", err
	}
	if !strings.EqualFold(cert, u.certPin) {
		return "", errors.New("APK 签名证书指纹不匹配")
	}
	dest := filepath.Join(destDir, a.Name)
	if err = os.Rename(f.Name(), dest); err != nil {
		return "", err
	}
	return dest, nil
}

// DiscoverLocalAPK checks sibling APKs beside the running executable first,
// then an explicit remembered path, and finally quest-apk/Build/ABPlayer*.apk.
func DiscoverLocalAPK(abPlayerDir, explicitPath string) *LocalAPK {
	exeDir := ""
	if exe, err := os.Executable(); err == nil {
		exeDir = filepath.Dir(exe)
	}
	return discoverLocalAPKIn(exeDir, abPlayerDir, explicitPath)
}

func discoverLocalAPKIn(exeDir, abPlayerDir, explicitPath string) *LocalAPK {
	type candidate struct {
		path     string
		adjacent bool
	}
	var candidates []candidate
	if dir := strings.TrimSpace(exeDir); dir != "" {
		candidates = append(candidates,
			candidate{filepath.Join(dir, "ABPlayer-Release.apk"), true},
			candidate{filepath.Join(dir, "ABPlayer.apk"), true},
		)
	}
	if p := strings.TrimSpace(explicitPath); p != "" {
		adj := exeDir != "" && strings.EqualFold(filepath.Clean(filepath.Dir(p)), filepath.Clean(exeDir))
		candidates = append(candidates, candidate{p, adj})
	}
	if dir := strings.TrimSpace(abPlayerDir); dir != "" {
		candidates = append(candidates,
			candidate{filepath.Join(dir, "Build", "ABPlayer-Release.apk"), false},
			candidate{filepath.Join(dir, "Build", "ABPlayer.apk"), false},
		)
	}
	for _, cand := range candidates {
		info, err := os.Stat(cand.path)
		if err == nil && !info.IsDir() {
			return &LocalAPK{
				Path:     cand.path,
				Name:     filepath.Base(cand.path),
				Size:     info.Size(),
				ModTime:  info.ModTime(),
				Adjacent: cand.adjacent,
			}
		}
	}
	return nil
}

// NormalizeVersion strips leading "v"/"V" for clean version comparison.
func NormalizeVersion(v string) string {
	return strings.TrimLeft(strings.TrimSpace(v), "vV")
}
