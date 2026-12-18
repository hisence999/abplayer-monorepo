package adb

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os/exec"
	"regexp"
	"strconv"
	"strings"
	"time"

	"ab-player-desktop/internal/config"
)

// InstalledProvider describes a standalone media-source provider APK currently installed on a headset.
type InstalledProvider struct {
	Package      string
	ServiceName  string
	AuthActivity string
	Label        string
	Dialect      string
	VersionName  string
	VersionCode  int
}

var (
	reAndroidPackage   = regexp.MustCompile(`^[a-zA-Z][a-zA-Z0-9_]*(\.[a-zA-Z][a-zA-Z0-9_]*)+$`)
	reAndroidComponent = regexp.MustCompile(`^[a-zA-Z0-9_.$]+$`)
	reRelayReady       = regexp.MustCompile(`ready\s+nonce=([a-zA-Z0-9_-]{1,32})\s+port=([0-9]{1,5})\b`)
)

// IsValidPackageID reports whether pkg is a syntactically valid Android application ID.
func IsValidPackageID(pkg string) bool {
	return len(pkg) <= 128 && reAndroidPackage.MatchString(pkg)
}

// IsReservedAppPackage refuses overwriting or uninstalling ABPlayer's own distribution/personal APKs.
func IsReservedAppPackage(pkg string) bool {
	p := strings.TrimSpace(pkg)
	return p == "" || p == config.DefaultAppID || p == "com.abplayer.vr" || p == "com.abplayer.xr"
}

func (c *Client) anyPackageInfo(ctx context.Context, serial, packageID string) (packageVersion, error) {
	if serial == "" || !IsValidPackageID(packageID) {
		return packageVersion{}, errors.New("未选择有效设备或包名")
	}
	out, err := c.run(ctx, 5*time.Second, c.targetArgs(serial, "shell", "dumpsys", "package", shellQuote(packageID))...)
	if err != nil {
		return packageVersion{}, err
	}
	return parsePackage(out, packageID)
}

// InstallProviderAPK validates that apkPath is a non-reserved APK declaring an exported
// com.abplayer.action.MEDIA_PROVIDER service, refuses downgrades, installs it via ADB,
// and verifies the resulting version on the target headset (Quest or PICO).
// Provider APKs carry no XR runtime library and use their own signing key, so platform
// checkPlatform() is intentionally skipped here.
func (c *Client) InstallProviderAPK(ctx context.Context, serial, apkPath string, onLine func(string)) (ProviderAPKInfo, error) {
	if strings.TrimSpace(apkPath) == "" {
		return ProviderAPKInfo{}, errors.New("插件 APK 路径为空")
	}
	want, err := InspectProviderAPK(apkPath)
	if err != nil {
		return ProviderAPKInfo{}, err
	}
	if !IsValidPackageID(want.Package) {
		return ProviderAPKInfo{}, errors.New("插件 APK 包名无效")
	}
	if IsReservedAppPackage(want.Package) {
		return ProviderAPKInfo{}, fmt.Errorf("拒绝将主应用包 %s 作为插件安装", want.Package)
	}
	devices, err := c.Devices(ctx, "")
	if err != nil {
		return ProviderAPKInfo{}, err
	}
	if serial == "" || SelectHeadset(devices, serial) == nil {
		return ProviderAPKInfo{}, errors.New("所选头显未连接或未授权")
	}
	old, err := c.anyPackageInfo(ctx, serial, want.Package)
	if err != nil {
		return ProviderAPKInfo{}, err
	}
	if old.code > want.VersionCode {
		return ProviderAPKInfo{}, fmt.Errorf("拒绝降级插件 %s (%d → %d)", want.Package, old.code, want.VersionCode)
	}
	if onLine != nil {
		if old.code > 0 {
			onLine(fmt.Sprintf("%s · %s (%d) → %s (%d)", want.Package, old.name, old.code, want.VersionName, want.VersionCode))
		} else {
			onLine(fmt.Sprintf("安装插件 %s (%s)", want.Label, want.Package))
		}
	}
	args := c.targetArgs(serial, "install", "-r", apkPath)
	runCtx, cancel := context.WithTimeout(ctx, 3*time.Minute)
	defer cancel()

	cmd := exec.CommandContext(runCtx, c.bin(), args...)
	HideWindow(cmd)
	var combined bytes.Buffer
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return ProviderAPKInfo{}, err
	}
	cmd.Stderr = cmd.Stdout
	if err := cmd.Start(); err != nil {
		return ProviderAPKInfo{}, err
	}
	sc := bufio.NewScanner(stdout)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		combined.WriteString(line + "\n")
		if onLine != nil {
			onLine(line)
		}
	}
	if err := cmd.Wait(); err != nil {
		msg := strings.TrimSpace(combined.String())
		if msg == "" {
			msg = err.Error()
		}
		return ProviderAPKInfo{}, fmt.Errorf("ADB 安装插件失败: %s", msg)
	}
	if !strings.Contains(combined.String(), "Success") {
		return ProviderAPKInfo{}, fmt.Errorf("ADB 安装插件未确认成功: %s", strings.TrimSpace(combined.String()))
	}
	got, err := c.anyPackageInfo(ctx, serial, want.Package)
	if err != nil {
		return ProviderAPKInfo{}, err
	}
	if got.name != want.VersionName || got.code != want.VersionCode {
		return ProviderAPKInfo{}, fmt.Errorf("插件安装后版本不匹配，预期 %s (%d)，实测 %s (%d)", want.VersionName, want.VersionCode, got.name, got.code)
	}
	if onLine != nil {
		onLine(fmt.Sprintf("已安装插件 %s %s (%d)", want.Label, got.name, got.code))
	}
	return want, nil
}

// ListInstalledProviders discovers non-reserved exported MEDIA_PROVIDER services on the headset.
func (c *Client) ListInstalledProviders(ctx context.Context, serial string) ([]InstalledProvider, error) {
	if serial == "" {
		return nil, errors.New("未选择头显")
	}
	// 128 == PackageManager.GET_META_DATA; some Android builds ignore or omit it in text output,
	// so fall back gracefully to ServiceInfo nonLocalizedLabel / packageName.
	out, err := c.run(ctx, 8*time.Second, c.targetArgs(serial, "shell", "pm", "query-services", "--query-flags", "128", "-a", MediaProviderAction)...)
	if err != nil {
		out, err = c.run(ctx, 8*time.Second, c.targetArgs(serial, "shell", "pm", "query-services", "-a", MediaProviderAction)...)
		if err != nil {
			return nil, err
		}
	}
	list := parseQueryServices(out)
	authMap := c.queryProviderAuthActivities(ctx, serial)
	for i := range list {
		if act, ok := authMap[list[i].Package]; ok {
			list[i].AuthActivity = act
		}
		if info, err := c.anyPackageInfo(ctx, serial, list[i].Package); err == nil && info.code > 0 {
			list[i].VersionName = info.name
			list[i].VersionCode = info.code
		}
	}
	return list, nil
}

func (c *Client) queryProviderAuthActivities(ctx context.Context, serial string) map[string]string {
	out, err := c.run(ctx, 6*time.Second, c.targetArgs(serial, "shell", "cmd", "package", "query-activities",
		"-a", MediaProviderAuthAction, "-c", "android.intent.category.DEFAULT")...)
	if err != nil {
		out, err = c.run(ctx, 6*time.Second, c.targetArgs(serial, "shell", "pm", "query-activities",
			"-a", MediaProviderAuthAction, "-c", "android.intent.category.DEFAULT")...)
		if err != nil {
			return nil
		}
	}
	return parseQueryAuthActivities(out)
}

func parseQueryAuthActivities(out string) map[string]string {
	if strings.Contains(out, "No activities found") {
		return nil
	}
	res := make(map[string]string)
	type block struct {
		inAct    bool
		inApp    bool
		name     string
		pkg      string
		enabled  bool
		exported bool
	}
	var cur *block
	flush := func() {
		if cur == nil {
			return
		}
		if cur.pkg != "" && cur.name != "" && cur.enabled && cur.exported &&
			IsValidPackageID(cur.pkg) && !IsReservedAppPackage(cur.pkg) && reAndroidComponent.MatchString(cur.name) {
			if _, exists := res[cur.pkg]; !exists {
				res[cur.pkg] = cur.name
			}
		}
		cur = nil
	}
	sc := bufio.NewScanner(strings.NewReader(out))
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if strings.HasPrefix(line, "Activity #") {
			flush()
			cur = &block{enabled: true}
			continue
		}
		if cur == nil {
			continue
		}
		if line == "ActivityInfo:" {
			cur.inAct = true
			cur.inApp = false
			continue
		}
		if line == "ApplicationInfo:" {
			cur.inApp = true
			continue
		}
		if !cur.inAct || cur.inApp {
			continue
		}
		if strings.HasPrefix(line, "name=") && cur.name == "" {
			cur.name = strings.TrimSpace(strings.TrimPrefix(line, "name="))
		} else if strings.HasPrefix(line, "packageName=") && cur.pkg == "" {
			cur.pkg = strings.TrimSpace(strings.TrimPrefix(line, "packageName="))
		} else if strings.Contains(line, "enabled=") && strings.Contains(line, "exported=") {
			for _, tok := range strings.Fields(line) {
				if tok == "enabled=false" {
					cur.enabled = false
				} else if tok == "exported=true" {
					cur.exported = true
				} else if tok == "exported=false" {
					cur.exported = false
				}
			}
		}
	}
	flush()
	return res
}

func parseRelayReadyPort(logOutput, nonce string) (int, bool) {
	if nonce == "" {
		return 0, false
	}
	matches := reRelayReady.FindAllStringSubmatch(logOutput, -1)
	for i := len(matches) - 1; i >= 0; i-- {
		if matches[i][1] != nonce {
			continue
		}
		port, err := strconv.Atoi(matches[i][2])
		if err == nil && port >= 1024 && port <= 65535 {
			return port, true
		}
	}
	return 0, false
}

// ProbeProviderRelay checks whether host:port serves an active provider cross-screen relay
// (bypassing any system HTTP proxy) and returns its http:// URL on success.
func ProbeProviderRelay(ctx context.Context, host string, port int) (string, error) {
	ip := net.ParseIP(strings.TrimSpace(host))
	if ip == nil || ip.To4() == nil {
		return "", errors.New("无效的头显 IPv4 地址")
	}
	if port < 1024 || port > 65535 {
		return "", errors.New("端口需在 1024–65535 之间")
	}
	baseURL := fmt.Sprintf("http://%s:%d", ip.To4().String(), port)
	reqCtx, cancel := context.WithTimeout(ctx, 2500*time.Millisecond)
	defer cancel()
	req, err := http.NewRequestWithContext(reqCtx, http.MethodGet, baseURL+"/api/state", nil)
	if err != nil {
		return "", err
	}
	client := &http.Client{
		Transport: &http.Transport{Proxy: nil, DisableKeepAlives: true},
		CheckRedirect: func(*http.Request, []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}
	resp, err := client.Do(req)
	if err != nil {
		return "", fmt.Errorf("无法连接 %s（请确认头显已点开「登录 → 跨屏扫码」且端口为 %d，并检查局域网未开启 AP 隔离）", baseURL, port)
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 4096))
	if resp.Header.Get(ProviderRelayHeader) == "1" && (resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusOK) {
		return baseURL, nil
	}
	// Backwards-compatible check for provider relays predating the X-ABP-Relay header.
	ct := strings.ToLower(resp.Header.Get("Content-Type"))
	if strings.Contains(ct, "application/json") &&
		((resp.StatusCode == http.StatusUnauthorized && bytes.Contains(body, []byte(`"unauthorized"`))) ||
			(resp.StatusCode == http.StatusOK && bytes.Contains(body, []byte(`"signedIn"`)))) {
		return baseURL, nil
	}
	return "", fmt.Errorf("%s 返回了非跨屏登录服务响应（HTTP %d）", baseURL, resp.StatusCode)
}

// OpenProviderAuthRelay launches a registered provider's optional MEDIA_PROVIDER_AUTH activity
// with AUTO_RELAY=true and a non-secret nonce, reads the announced ephemeral port from logcat
// (never reading or passing PINs/cookies/tokens), and forwards it to a local loopback port.
func (c *Client) OpenProviderAuthRelay(ctx context.Context, serial, packageID string) (int, error) {
	pkg := strings.TrimSpace(packageID)
	if !IsValidPackageID(pkg) || IsReservedAppPackage(pkg) {
		return 0, errors.New("无效或受保护的插件包名")
	}
	devices, err := c.Devices(ctx, "")
	if err != nil {
		return 0, err
	}
	if serial == "" || SelectHeadset(devices, serial) == nil {
		return 0, errors.New("所选头显未连接或未授权")
	}
	installed, err := c.ListInstalledProviders(ctx, serial)
	if err != nil {
		return 0, fmt.Errorf("无法核验头显已安装插件: %w", err)
	}
	authAct := ""
	for _, p := range installed {
		if p.Package == pkg {
			authAct = p.AuthActivity
			break
		}
	}
	if authAct == "" || !reAndroidComponent.MatchString(authAct) {
		return 0, errors.New("该插件未声明支持的登录页（请确认已安装最新插件包）")
	}
	var nb [8]byte
	if _, err := rand.Read(nb[:]); err != nil {
		return 0, err
	}
	nonce := hex.EncodeToString(nb[:])

	_ = c.WakeScreen(ctx, serial)
	component := pkg + "/" + authAct
	startArgs := c.targetArgs(serial, "shell", "am", "start",
		"-n", shellQuote(component),
		"-a", shellQuote(MediaProviderAuthAction),
		"-c", "android.intent.category.DEFAULT",
		"--ez", shellQuote(ProviderAuthAutoRelayExtra), "true",
		"--es", shellQuote(ProviderAuthRelayNonceExtra), shellQuote(nonce),
	)
	out, err := c.run(ctx, 10*time.Second, startArgs...)
	if err != nil || strings.Contains(out, "Error:") || strings.Contains(out, "Exception") {
		msg := strings.TrimSpace(out)
		if msg == "" && err != nil {
			msg = err.Error()
		}
		return 0, fmt.Errorf("无法拉起插件登录页: %s", msg)
	}

	deadline := time.Now().Add(4500 * time.Millisecond)
	remotePort := 0
	for time.Now().Before(deadline) {
		if ctx.Err() != nil {
			return 0, ctx.Err()
		}
		// Do not pass -t <N>: Android logcat truncates the global buffer before filtering by tag,
		// so wake-up chatter drops the ABPProviderRelay line.
		logs, logErr := c.run(ctx, 3*time.Second, c.targetArgs(serial, "logcat", "-d", "-v", "brief", "-s", ProviderRelayLogTag+":I")...)
		if logErr == nil {
			if p, ok := parseRelayReadyPort(logs, nonce); ok {
				remotePort = p
				break
			}
		}
		select {
		case <-ctx.Done():
			return 0, ctx.Err()
		case <-time.After(250 * time.Millisecond):
		}
	}
	if remotePort == 0 {
		if fallbackLocal, fErr := c.Forward(ctx, serial, ProviderRelayDefaultPort); fErr == nil {
			if _, pErr := ProbeProviderRelay(ctx, "127.0.0.1", fallbackLocal); pErr == nil {
				return fallbackLocal, nil
			}
			_ = c.ForwardRemove(ctx, serial, fallbackLocal)
		}
		return 0, errors.New("未收到插件跨屏端口（请确认 USB 已连接且头显已亮屏解锁）")
	}
	localPort, err := c.Forward(ctx, serial, remotePort)
	if err != nil {
		return 0, fmt.Errorf("建立 USB 端口转发失败: %w", err)
	}
	return localPort, nil
}

// UninstallProviderAPK uninstalls a currently registered standalone media-source provider package.
func (c *Client) UninstallProviderAPK(ctx context.Context, serial, packageID string) error {
	pkg := strings.TrimSpace(packageID)
	if !IsValidPackageID(pkg) || IsReservedAppPackage(pkg) {
		return errors.New("拒绝卸载主应用或无效包名")
	}
	devices, err := c.Devices(ctx, "")
	if err != nil {
		return err
	}
	if serial == "" || SelectHeadset(devices, serial) == nil {
		return errors.New("所选头显未连接或未授权")
	}
	installed, err := c.ListInstalledProviders(ctx, serial)
	if err != nil {
		return fmt.Errorf("无法核验头显已安装插件: %w", err)
	}
	found := false
	for _, p := range installed {
		if p.Package == pkg {
			found = true
			break
		}
	}
	if !found {
		return fmt.Errorf("包 %s 不是当前已注册的媒体源插件，已拒绝卸载", pkg)
	}
	out, err := c.run(ctx, 30*time.Second, c.targetArgs(serial, "uninstall", pkg)...)
	if err != nil {
		return fmt.Errorf("卸载插件失败: %w", err)
	}
	if !strings.Contains(out, "Success") {
		return fmt.Errorf("卸载插件未确认成功: %s", strings.TrimSpace(out))
	}
	return nil
}

func parseQueryServices(out string) []InstalledProvider {
	if strings.Contains(out, "No services found") {
		return nil
	}
	var res []InstalledProvider
	seen := make(map[string]struct{})
	type block struct {
		inSvc     bool
		inApp     bool
		name      string
		pkg       string
		label     string
		metaLabel string
		dialect   string
		enabled   bool
		exported  bool
	}
	var cur *block
	flush := func() {
		if cur == nil {
			return
		}
		if cur.pkg != "" && cur.name != "" && cur.enabled && cur.exported &&
			IsValidPackageID(cur.pkg) && !IsReservedAppPackage(cur.pkg) {
			key := cur.pkg + "/" + cur.name
			if _, dup := seen[key]; !dup {
				seen[key] = struct{}{}
				lbl := strings.TrimSpace(cur.metaLabel)
				if lbl == "" {
					lbl = strings.TrimSpace(cur.label)
				}
				if lbl == "" {
					lbl = cur.pkg
				}
				dial := strings.ToLower(strings.TrimSpace(cur.dialect))
				if dial == "" {
					dial = "tvcore-1"
				}
				res = append(res, InstalledProvider{
					Package:     cur.pkg,
					ServiceName: cur.name,
					Label:       lbl,
					Dialect:     dial,
				})
			}
		}
		cur = nil
	}

	sc := bufio.NewScanner(strings.NewReader(out))
	for sc.Scan() {
		raw := sc.Text()
		line := strings.TrimSpace(raw)
		if strings.HasPrefix(line, "Service #") {
			flush()
			cur = &block{enabled: true}
			continue
		}
		if cur == nil {
			continue
		}
		if line == "ServiceInfo:" {
			cur.inSvc = true
			cur.inApp = false
			continue
		}
		if line == "ApplicationInfo:" {
			cur.inApp = true
			continue
		}
		if !cur.inSvc {
			continue
		}
		if cur.inApp {
			continue
		}
		if strings.HasPrefix(line, "name=") && cur.name == "" {
			cur.name = strings.TrimSpace(strings.TrimPrefix(line, "name="))
		} else if strings.HasPrefix(line, "packageName=") && cur.pkg == "" {
			cur.pkg = strings.TrimSpace(strings.TrimPrefix(line, "packageName="))
		} else if strings.Contains(line, "nonLocalizedLabel=") && cur.label == "" {
			_, after, _ := strings.Cut(line, "nonLocalizedLabel=")
			if cut, _, ok := strings.Cut(after, " icon="); ok {
				after = cut
			}
			after = strings.TrimSpace(after)
			if after != "" && after != "null" {
				cur.label = after
			}
		} else if strings.Contains(line, "enabled=") && strings.Contains(line, "exported=") {
			for _, tok := range strings.Fields(line) {
				if tok == "enabled=false" {
					cur.enabled = false
				} else if tok == "exported=true" {
					cur.exported = true
				} else if tok == "exported=false" {
					cur.exported = false
				}
			}
		} else if strings.Contains(line, "metaData=") {
			if v := extractBundleString(line, ProviderMetaLabel); v != "" {
				cur.metaLabel = v
			}
			if v := extractBundleString(line, ProviderMetaDialect); v != "" {
				cur.dialect = v
			}
		}
	}
	flush()
	return res
}

func extractBundleString(line, key string) string {
	needle := key + "="
	idx := strings.Index(line, needle)
	if idx < 0 {
		return ""
	}
	rest := line[idx+len(needle):]
	for i := 0; i < len(rest); i++ {
		if rest[i] == ',' || rest[i] == '}' || rest[i] == ']' {
			return strings.TrimSpace(rest[:i])
		}
	}
	return strings.TrimSpace(rest)
}
