package adb

import (
	"bufio"
	"bytes"
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/embedded"
)

// Device describes a connected Android / Meta Quest ADB target.
type Device struct {
	Serial         string
	State          string // "device", "unauthorized", "offline"
	Model          string
	Product        string
	Hardware       string
	Wireless       bool
	AppVer         string
	AppCode        int
	Installed      bool
	PackageChecked bool // dumpsys returned a verified version or explicit absence
}

// Client wraps local adb CLI operations cleanly with zero console window flashes.
type Client struct {
	Binary string
}

var bundleFolder = embedded.ADBFolder()

func bundledDir() string {
	return filepath.Join(config.AppDataDir(), "runtime", bundleFolder)
}

func InstallBundled() error {
	return embedded.ExtractADB(bundledDir())
}

// Prefer an explicit override, then the shipped copy. Only dev builds need PATH.
func NewClient(binary string) *Client {
	return &Client{Binary: strings.TrimSpace(binary)}
}

func (c *Client) bin() string {
	if c != nil && c.Binary != "" {
		return c.Binary
	}
	if len(embedded.ADBZip) > 0 {
		return filepath.Join(bundledDir(), "adb.exe")
	}
	return "adb"
}

// Available reports whether adb is callable.
func (c *Client) Available(ctx context.Context) bool {
	_, err := c.run(ctx, 5*time.Second, "version")
	return err == nil
}

// IsWirelessSerial reports whether an ADB serial is a wireless TCP/IP or mDNS target.
func IsWirelessSerial(serial string) bool {
	return config.IsWirelessDeviceSerial(serial)
}

func (d Device) IsWireless() bool {
	return d.Wireless || IsWirelessSerial(d.Serial)
}

func (d Device) OnlineQuest() bool {
	model := strings.ToLower(d.Model)
	return !d.IsWireless() && d.State == "device" && d.Serial != "" && (strings.Contains(model, "quest") ||
		strings.EqualFold(d.Product, "eureka") || strings.EqualFold(d.Product, "panther") ||
		strings.EqualFold(d.Hardware, "eureka") || strings.EqualFold(d.Hardware, "panther"))
}

// Never silently substitute another headset when the chosen one goes offline.
func SelectQuest(devices []Device, serial string) *Device {
	var selected *Device
	for i := range devices {
		if !devices[i].OnlineQuest() || (serial != "" && devices[i].Serial != serial) {
			continue
		}
		if selected != nil {
			return nil
		}
		selected = &devices[i]
	}
	return selected
}

// Devices lists ADB targets but only probes packages on online headsets.
func (c *Client) Devices(ctx context.Context, packageID string) ([]Device, error) {
	// Starting a cold Windows adb daemon can take longer than five seconds.
	out, err := c.run(ctx, 10*time.Second, "devices", "-l")
	if err != nil {
		return nil, err
	}
	devices := ParseDevices(out)
	if packageID != "" {
		for i := range devices {
			if !devices[i].OnlineQuest() {
				continue
			}
			p, err := c.packageInfo(ctx, devices[i].Serial, packageID)
			devices[i].AppVer, devices[i].AppCode = p.name, p.code
			devices[i].PackageChecked = err == nil
			devices[i].Installed = err == nil && p.code > 0
		}
	}
	return devices, nil
}

// ParseDevices parses `adb devices -l` stdout into Device structs.
func ParseDevices(out string) []Device {
	var list []Device
	sc := bufio.NewScanner(strings.NewReader(out))
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" || strings.HasPrefix(line, "List of devices") || strings.HasPrefix(line, "*") {
			continue
		}
		fields := strings.Fields(line)
		if len(fields) < 2 {
			continue
		}
		d := Device{
			Serial:   fields[0],
			State:    fields[1],
			Wireless: IsWirelessSerial(fields[0]),
		}
		for _, tok := range fields[2:] {
			if k, v, ok := strings.Cut(tok, ":"); ok {
				switch k {
				case "model":
					d.Model = strings.ReplaceAll(v, "_", " ")
				case "product":
					d.Product = v
				case "device":
					d.Hardware = v
				}
			}
		}
		if d.Model == "" {
			if strings.Contains(strings.ToLower(d.Product), "eureka") {
				d.Model = "Meta Quest 3"
			} else if strings.Contains(strings.ToLower(d.Product), "panther") {
				d.Model = "Meta Quest 3S"
			} else {
				d.Model = d.Serial
			}
		}
		list = append(list, d)
	}
	return list
}

var (
	reVersionName = regexp.MustCompile(`versionName=([^\s]+)`)
	reVersionCode = regexp.MustCompile(`versionCode=(\d+)`)
)

// InstalledPackage queries versionName and versionCode of a package on a device.
func (c *Client) InstalledPackage(ctx context.Context, serial, packageID string) (string, int, bool) {
	p, err := c.packageInfo(ctx, serial, packageID)
	return p.name, p.code, err == nil && p.code > 0
}

func (c *Client) packageInfo(ctx context.Context, serial, packageID string) (packageVersion, error) {
	if serial == "" || packageID != config.DefaultAppID {
		return packageVersion{}, errors.New("未选择分发包或设备")
	}
	out, err := c.run(ctx, 5*time.Second, c.targetArgs(serial, "shell", "dumpsys", "package", shellQuote(packageID))...)
	if err != nil {
		return packageVersion{}, err
	}
	return parsePackage(out, packageID)
}

func parsePackage(out, packageID string) (packageVersion, error) {
	_, section, found := strings.Cut(out, "Package ["+packageID+"]")
	if !found {
		if strings.Contains(out, "Unable to find package: "+packageID) {
			return packageVersion{}, nil
		}
		return packageVersion{}, errors.New("无法核对头显已安装包名")
	}
	out, _, _ = strings.Cut(section, "Package [")
	var ver string
	var code int
	if m := reVersionName.FindStringSubmatch(out); len(m) == 2 {
		ver = strings.TrimSpace(m[1])
	}
	if m := reVersionCode.FindStringSubmatch(out); len(m) == 2 {
		code, _ = strconv.Atoi(m[1])
	}
	if ver == "" || code <= 0 {
		return packageVersion{}, errors.New("头显未返回有效版本号")
	}
	return packageVersion{packageID, ver, code}, nil
}

// InstallAPK refuses foreign packages and downgrades before invoking adb.
func (c *Client) InstallAPK(ctx context.Context, serial, apkPath string, onLine func(string)) error {
	if strings.TrimSpace(apkPath) == "" {
		return errors.New("APK 路径为空")
	}
	want, err := inspectAPK(apkPath)
	if err != nil {
		return err
	}
	if want.pkg != config.DefaultAppID {
		return fmt.Errorf("仅可安装 %s，已拒绝其他包", config.DefaultAppID)
	}
	devices, err := c.Devices(ctx, "")
	if err != nil {
		return err
	}
	if serial == "" || SelectQuest(devices, serial) == nil {
		return errors.New("所选 Quest 未连接或未授权")
	}
	old, err := c.packageInfo(ctx, serial, config.DefaultAppID)
	if err != nil {
		return err
	}
	if old.code > want.code {
		return fmt.Errorf("拒绝降级 (%d → %d)", old.code, want.code)
	}
	if onLine != nil {
		onLine(fmt.Sprintf("%s · %s (%d) → %s (%d)", want.pkg, old.name, old.code, want.name, want.code))
	}
	args := c.targetArgs(serial, "install", "-r", apkPath)
	ctx, cancel := context.WithTimeout(ctx, 3*time.Minute)
	defer cancel()

	cmd := exec.CommandContext(ctx, c.bin(), args...)
	HideWindow(cmd)
	var combined bytes.Buffer
	stdout, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	cmd.Stderr = cmd.Stdout
	if err := cmd.Start(); err != nil {
		return err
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
		return fmt.Errorf("ADB 安装失败: %s", msg)
	}
	if !strings.Contains(combined.String(), "Success") {
		return fmt.Errorf("ADB 安装未确认成功: %s", strings.TrimSpace(combined.String()))
	}
	got, err := c.packageInfo(ctx, serial, config.DefaultAppID)
	if err != nil {
		return err
	}
	if got != want {
		return fmt.Errorf("安装后版本不匹配，预期 %s (%d)，实测 %s (%d)", want.name, want.code, got.name, got.code)
	}
	if onLine != nil {
		onLine(fmt.Sprintf("已核验 %s %s (%d)", got.pkg, got.name, got.code))
	}
	return nil
}

// Reverse sets up `adb reverse tcp:<remotePort> tcp:<localPort>` for loopback config pairing.
func (c *Client) Reverse(ctx context.Context, serial string, port int) error {
	if serial == "" {
		return errors.New("未选择头显")
	}
	spec := fmt.Sprintf("tcp:%d", port)
	_, err := c.run(ctx, 6*time.Second, c.targetArgs(serial, "reverse", "--no-rebind", spec, spec)...)
	return err
}

// ReverseRemove tears down a previously configured `adb reverse` port forward.
func (c *Client) ReverseRemove(ctx context.Context, serial string, port int) error {
	spec := fmt.Sprintf("tcp:%d", port)
	_, err := c.run(ctx, 4*time.Second, c.targetArgs(serial, "reverse", "--remove", spec)...)
	return err
}

func shellQuote(s string) string { return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'" }

// WakeScreen sends a standard Android wakeup keyevent so a sleeping headset can receive the pairing intent.
func (c *Client) WakeScreen(ctx context.Context, serial string) error {
	if serial == "" {
		return nil
	}
	_, err := c.run(ctx, 4*time.Second, c.targetArgs(serial, "shell", "input", "keyevent", "KEYCODE_WAKEUP")...)
	return err
}

// StartDeepLink sends an ACTION_VIEW DeepLink to the target Quest package.
// IMPORTANT: Never pass plaintext secrets (cookies/tokens) inside uri; only pass ephemeral pairing URLs.
func (c *Client) StartDeepLink(ctx context.Context, serial, packageID, uri string) error {
	if serial == "" || packageID != config.DefaultAppID || !strings.HasPrefix(uri, config.PairingScheme+"://config?") {
		return errors.New("头显或分发版配对地址无效")
	}
	args := c.targetArgs(serial, "shell", "am", "start",
		"-a", "android.intent.action.VIEW",
		"-d", shellQuote(uri), "-p", shellQuote(packageID),
	)
	out, err := c.run(ctx, 8*time.Second, args...)
	if err != nil || strings.Contains(out, "Error:") || strings.Contains(out, "Exception") {
		return errors.New("无法打开头显配对入口，请检查分发版 APK")
	}
	return nil
}

// ReconnectOffline asks the adb server to reset unauthorized/offline transports
// so the headset re-initiates RSA authorization without changing local keys.
func (c *Client) ReconnectOffline(ctx context.Context) error {
	_, err := c.run(ctx, 8*time.Second, "reconnect", "offline")
	return err
}

// ResetAuthKeys stops adb, renames existing ~/.android/adbkey* to timestamped
// backups (never deleting them), and restarts adb so a fresh RSA key is sent.
func (c *Client) ResetAuthKeys(ctx context.Context) (bool, error) {
	_, _ = c.run(ctx, 8*time.Second, "kill-server")
	home, err := os.UserHomeDir()
	if err != nil || strings.TrimSpace(home) == "" {
		return false, errors.New("无法定位用户目录以备份 ADB 密钥")
	}
	backedUp, err := backupAuthKeys(filepath.Join(home, ".android"), time.Now())
	if err != nil {
		return backedUp, err
	}
	if _, err := c.run(ctx, 12*time.Second, "start-server"); err != nil {
		return backedUp, fmt.Errorf("重启 ADB 服务失败: %w", err)
	}
	return backedUp, nil
}

func backupAuthKeys(androidDir string, now time.Time) (bool, error) {
	stamp := now.Format("20060102-150405")
	backedUp := false
	for _, name := range []string{"adbkey", "adbkey.pub"} {
		src := filepath.Join(androidDir, name)
		if _, err := os.Stat(src); err != nil {
			if os.IsNotExist(err) {
				continue
			}
			return backedUp, err
		}
		dst := filepath.Join(androidDir, name+".bak-"+stamp)
		for suffix := 1; suffix <= 9; suffix++ {
			if _, err := os.Stat(dst); os.IsNotExist(err) {
				break
			}
			dst = filepath.Join(androidDir, fmt.Sprintf("%s.bak-%s-%d", name, stamp, suffix))
		}
		var renameErr error
		for attempt := 0; attempt < 4; attempt++ {
			if attempt > 0 {
				time.Sleep(150 * time.Millisecond)
			}
			renameErr = os.Rename(src, dst)
			if renameErr == nil {
				break
			}
		}
		if renameErr != nil {
			return backedUp, fmt.Errorf("备份旧 %s 失败: %w", name, renameErr)
		}
		backedUp = true
	}
	return backedUp, nil
}

func (c *Client) targetArgs(serial string, rest ...string) []string {
	if strings.TrimSpace(serial) == "" {
		return rest
	}
	out := make([]string, 0, len(rest)+2)
	out = append(out, "-s", serial)
	out = append(out, rest...)
	return out
}

func (c *Client) run(ctx context.Context, timeout time.Duration, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, timeout)
	defer cancel()
	cmd := exec.CommandContext(ctx, c.bin(), args...)
	HideWindow(cmd)
	var out bytes.Buffer
	cmd.Stdout = &out
	cmd.Stderr = &out
	if err := cmd.Run(); err != nil {
		msg := strings.TrimSpace(out.String())
		if msg == "" {
			msg = err.Error()
		}
		return out.String(), errors.New(msg)
	}
	return out.String(), nil
}
