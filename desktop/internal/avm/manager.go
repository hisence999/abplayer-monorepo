package avm

import (
	"bufio"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"time"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/bootstrap"
	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/service"
)

// HealthInfo summarizes GET /api/health.
type HealthInfo struct {
	LibraryID     string `json:"library_id"`
	DBPath        string `json:"db_path"`
	BindScope     string `json:"bind_scope"`
	OK            bool   `json:"ok"`
	Version       string `json:"version"`
	LANPeerIP     string `json:"lan_peer_ip,omitempty"`
	LANPeerActive bool   `json:"lan_peer_active,omitempty"`
	LANPeerSeen   bool   `json:"lan_peer_seen,omitempty"`
}

// ServerInfo summarizes localhost-exempt GET /api/server/info.
type ServerInfo struct {
	Host               string   `json:"host"`
	Port               int      `json:"port"`
	AccessToken        string   `json:"access_token"`
	RequireTokenRemote bool     `json:"require_token_remote"`
	LANAddresses       []string `json:"lan_addresses"`
	LocalURL           string   `json:"local_url"`
	AppVersion         string   `json:"app_version"`
	BuildDate          string   `json:"build_date"`
}

// PackStatus tracks clean single-file PyInstaller packaging progress and privacy audit results.
type PackStatus struct {
	Running       bool
	Progress      float64 // 0..1
	Stage         string
	OutputEXE     string
	CleanDir      string
	SHA256        string
	SizeBytes     int64
	CleanVerified bool
	AuditSummary  string
	Error         string
	FinishedAt    time.Time
}

// Manager supervises the local avm-server fork (quest3-client) and clean packaging.
type Manager struct {
	mu       sync.Mutex
	dir      string
	port     int
	child    service.Child
	closing  bool
	logs     []string
	packLogs []string
	maxLogs  int
	pack     PackStatus
	packStop context.CancelFunc
	http     *http.Client
	runtime  *bootstrap.RuntimeManager
	onChange func()
}

// NewManager creates an AVM backend supervisor.
func NewManager(dir string, port int, rt *bootstrap.RuntimeManager, onChange func()) *Manager {
	if port <= 0 {
		port = config.AvmPort()
	}
	return &Manager{
		dir:      dir,
		port:     port,
		maxLogs:  200,
		http:     &http.Client{Timeout: 4 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }},
		runtime:  rt,
		onChange: onChange,
	}
}

func (m *Manager) Configure(dir string, port int) {
	m.mu.Lock()
	if m.port != port || m.dir != dir {
		m.child.Observe(false)
	}
	m.dir = strings.TrimSpace(dir)
	if port > 0 {
		m.port = port
	}
	m.mu.Unlock()
}

func (m *Manager) BaseURL() string {
	m.mu.Lock()
	p := m.port
	m.mu.Unlock()
	return fmt.Sprintf("http://127.0.0.1:%d", p)
}

func (m *Manager) Ownership() service.Ownership {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.child.Ownership()
}

func (m *Manager) ManagedRunning() bool { return m.Ownership() == service.Managed }

func (m *Manager) Logs() []string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.logs[:len(m.logs):len(m.logs)]
}

func (m *Manager) PackLogs() []string {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.packLogs[:len(m.packLogs):len(m.packLogs)]
}

func (m *Manager) PackState() PackStatus {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.pack
}

// GitBranch returns the current git branch of avm-server (e.g. quest3-client).
func (m *Manager) GitBranch(ctx context.Context) string {
	m.mu.Lock()
	dir := m.dir
	m.mu.Unlock()
	if dir == "" {
		return ""
	}
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "git", "-C", dir, "rev-parse", "--abbrev-ref", "HEAD")
	adb.HideWindow(cmd)
	out, err := cmd.Output()
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

func (m *Manager) Probe(ctx context.Context) (HealthInfo, error) {
	if config.IsPicoTest() && !m.ManagedRunning() {
		return HealthInfo{}, errors.New("当前 PICO 测试版尚未启动电脑共享服务")
	}
	base := m.BaseURL()
	var health HealthInfo
	err := m.getJSON(ctx, base+"/api/health", &health)
	m.mu.Lock()
	if config.IsPicoTest() && m.child.Ownership() != service.Managed {
		m.mu.Unlock()
		return HealthInfo{}, errors.New("当前 PICO 测试版的电脑共享服务已停止")
	}
	if base == fmt.Sprintf("http://127.0.0.1:%d", m.port) {
		m.child.Observe(err == nil && health.OK)
	}
	m.mu.Unlock()
	return health, err
}

func (m *Manager) ServerInfo(ctx context.Context) (ServerInfo, error) {
	var info ServerInfo
	err := m.getJSON(ctx, m.BaseURL()+"/api/server/info", &info)
	return info, err
}

func (m *Manager) MovieCount(ctx context.Context) (int, error) {
	var stats struct {
		Movies *int `json:"movies"`
	}
	if err := m.getJSON(ctx, m.BaseURL()+"/api/stats", &stats); err != nil {
		return 0, err
	}
	if stats.Movies == nil || *stats.Movies < 0 {
		return 0, errors.New("未返回有效影片数")
	}
	return *stats.Movies, nil
}

func (m *Manager) getJSON(ctx context.Context, rawURL string, dst any) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, rawURL, nil)
	if err != nil {
		return err
	}
	resp, err := m.http.Do(req)
	if err != nil {
		return err
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 300 {
		return fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	return json.NewDecoder(io.LimitReader(resp.Body, 2<<20)).Decode(dst)
}

// Start launches avm-server (`run.py serve --host 0.0.0.0 --port <port> --no-browser`),
// automatically provisioning a portable Python 3.11 .venv if missing.
func (m *Manager) Start(cfg config.Settings) error {
	m.mu.Lock()
	if m.child.Ownership() == service.Managed {
		m.mu.Unlock()
		return nil
	}
	dir := m.dir
	port := m.port
	rt := m.runtime
	m.mu.Unlock()

	if err := service.CheckTestPort(cfg, port); err != nil {
		return err
	}
	if dir == "" {
		return errors.New("未配置 AVM 片匣目录")
	}
	if rt == nil {
		return errors.New("AVM 片匣运行环境尚未初始化")
	}
	py, err := rt.EnsureServiceVenv(context.Background(), dir, "avm")
	if err != nil {
		return err
	}

	host, library := cfg.BindHost(), config.NewUUID()
	if cfg.Staging() {
		if !config.ValidUUID(cfg.StagingID) {
			return errors.New("隔离片库身份无效")
		}
		library = cfg.StagingID
	}
	cmd := exec.Command(py, filepath.Join(dir, "run.py"),
		"serve", "--host", host, "--port", strconv.Itoa(port), "--no-browser",
	)
	cmd.Dir = dir
	cmd.Env = bootstrap.ServiceEnv(cfg.Staging(),
		"ABPLAYER_DATA_DIR="+cfg.DataRoot,
		"AVM_DATA_DIR="+filepath.Join(cfg.DataRoot, "avm"),
		"AVM_DB_PATH="+cfg.AvmDbPath,
		"AVM_LIBRARY_ID="+library,
		"AVM_HOST="+host,
		"ABPLAYER_RELEASE_REPO="+config.ReleaseRepo(cfg.GitHubRepo),
		"AVM_PORT="+strconv.Itoa(port),
	)
	adb.HideWindow(cmd)

	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	cmd.Stderr = cmd.Stdout
	m.mu.Lock()
	if m.closing || m.dir != dir || m.port != port {
		m.mu.Unlock()
		pipe.Close()
		return errors.New("服务配置已变更或桌面已关闭")
	}
	if err = service.CheckTestPort(cfg, port); err == nil {
		err = m.child.Start(cmd)
	}
	m.mu.Unlock()
	if err != nil {
		pipe.Close()
		return err
	}
	m.appendLog(fmt.Sprintf("[desktop] 已启动 avm-server (:%d, pid=%d)", port, cmd.Process.Pid))

	go func() {
		sc := bufio.NewScanner(pipe)
		sc.Buffer(make([]byte, 0, 64*1024), 512*1024)
		for sc.Scan() {
			m.appendLog(sc.Text())
		}
		err := cmd.Wait()
		m.mu.Lock()
		m.child.Exited(cmd.Process)
		cb := m.onChange
		m.mu.Unlock()
		if err != nil {
			m.appendLog("[desktop] avm-server 已退出: " + err.Error())
		} else {
			m.appendLog("[desktop] avm-server 已停止")
		}
		if cb != nil {
			cb()
		}
	}()
	return nil
}

// Stop never resolves a PID by port.
func (m *Manager) Stop() error {
	m.mu.Lock()
	defer m.mu.Unlock()
	return m.child.Stop()
}

// Shutdown stops any running pack task and managed AVM server.
func (m *Manager) Shutdown() {
	m.mu.Lock()
	m.closing = true
	if m.packStop != nil {
		m.packStop()
		m.packStop = nil
	}
	m.mu.Unlock()
	_ = m.Stop()
}

// StartCleanPack runs optional frontend build + `python build.py` + privacy-stripped export into dist/clean-release/.
func (m *Manager) StartCleanPack(rebuildFrontend bool) error {
	m.mu.Lock()
	if m.pack.Running {
		m.mu.Unlock()
		return nil
	}
	dir := m.dir
	if dir == "" {
		m.mu.Unlock()
		return errors.New("未配置 avm-server 目录")
	}
	ctx, cancel := context.WithCancel(context.Background())
	m.packStop = cancel
	m.packLogs = nil
	m.pack = PackStatus{
		Running:  true,
		Progress: 0.05,
		Stage:    "校验源码环境…",
	}
	cb := m.onChange
	m.mu.Unlock()
	if cb != nil {
		cb()
	}

	go func() {
		defer func() {
			m.mu.Lock()
			m.packStop = nil
			m.mu.Unlock()
			if m.onChange != nil {
				m.onChange()
			}
		}()

		var py string
		if m.runtime != nil {
			m.setPackStage(0.08, "检查打包环境 (PyInstaller)…")
			var err error
			py, err = m.runtime.EnsurePackages(ctx, "AVM 打包", dir, "avm",
				[]string{"PyInstaller"}, []string{"pyinstaller"})
			if err != nil {
				m.failPack("准备 PyInstaller 失败: " + err.Error())
				return
			}
		} else {
			py = resolveAvmPython()
		}
		if py == "" {
			m.failPack("未找到可用的 Python 打包环境")
			return
		}

		webDistIndex := filepath.Join(dir, "web_dist", "index.html")
		if rebuildFrontend || !fileExists(webDistIndex) {
			if err := m.buildFrontend(ctx, filepath.Join(dir, "web_src")); err != nil {
				m.failPack("前端构建失败: " + err.Error())
				return
			}
		}

		m.setPackStage(0.30, "PyInstaller 单文件打包 (build.py)…")
		buildCmd := exec.CommandContext(ctx, py, "build.py")
		buildCmd.Dir = dir
		buildCmd.Env = append(os.Environ(), "PYTHONUNBUFFERED=1")
		adb.HideWindow(buildCmd)
		if err := m.streamPackCmd(buildCmd); err != nil {
			m.failPack("build.py 打包失败: " + err.Error())
			return
		}

		m.setPackStage(0.88, "整理独立可执行包…")
		exePath, err := findNewestAvmExe(filepath.Join(dir, "dist"))
		if err != nil {
			m.failPack(err.Error())
			return
		}

		cleanDir := filepath.Join(dir, "dist", "release")
		if err := os.MkdirAll(cleanDir, 0o755); err != nil {
			m.failPack("创建导出目录失败: " + err.Error())
			return
		}
		// Copy ONLY the standalone executable so runtime data/config never get bundled alongside it.
		dstExe := filepath.Join(cleanDir, filepath.Base(exePath))
		size, hash, err := copyFileAndHash(exePath, dstExe)
		if err != nil {
			m.failPack("导出可执行文件失败: " + err.Error())
			return
		}

		cleanOK, summary := AuditCleanReleaseDir(cleanDir)
		m.mu.Lock()
		m.pack = PackStatus{
			Running:       false,
			Progress:      1.0,
			Stage:         "打包完成",
			OutputEXE:     dstExe,
			CleanDir:      cleanDir,
			SHA256:        hash,
			SizeBytes:     size,
			CleanVerified: cleanOK,
			AuditSummary:  summary,
			FinishedAt:    time.Now(),
		}
		m.mu.Unlock()
		m.appendPackLog("[pack] " + filepath.Base(dstExe) + " · SHA256=" + hash[:16] + "…")
	}()
	return nil
}

func (m *Manager) buildFrontend(ctx context.Context, webDir string) error {
	run := func(args ...string) error {
		cmd := exec.CommandContext(ctx, "npm", args...)
		cmd.Dir = webDir
		adb.HideWindow(cmd)
		return m.streamPackCmd(cmd)
	}
	if info, err := os.Stat(filepath.Join(webDir, "node_modules")); err != nil || !info.IsDir() {
		m.setPackStage(0.12, "安装前端依赖 (npm ci)…")
		if err := run("ci"); err != nil {
			return fmt.Errorf("npm ci：%w", err)
		}
	}
	m.setPackStage(0.15, "构建前端静态资源 (web_src)…")
	return run("run", "build")
}

// CancelPack cancels an active build.
func (m *Manager) CancelPack() {
	m.mu.Lock()
	stop := m.packStop
	m.mu.Unlock()
	if stop != nil {
		stop()
	}
}

// AuditCleanReleaseDir verifies no private runtime data (data/, *.db, config.json, cookies, .env)
// exists inside the clean release export directory.
func AuditCleanReleaseDir(dir string) (bool, string) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return false, "无法读取导出目录: " + err.Error()
	}
	var bad []string
	exeCount := 0
	for _, e := range entries {
		name := strings.ToLower(e.Name())
		if e.IsDir() && (name == "data" || name == "cache" || name == ".venv") {
			bad = append(bad, e.Name())
			continue
		}
		if strings.HasSuffix(name, ".db") || strings.HasSuffix(name, ".sqlite3") ||
			strings.HasSuffix(name, ".cookies") || strings.HasSuffix(name, ".env") ||
			name == "config.json" || name == "cookies.txt" {
			bad = append(bad, e.Name())
			continue
		}
		if strings.HasSuffix(name, ".exe") {
			exeCount++
		}
	}
	if len(bad) > 0 {
		return false, "检测到敏感/运行期文件: " + strings.Join(bad, ", ")
	}
	if exeCount == 0 {
		return false, "未找到导出的单文件 EXE"
	}
	return true, fmt.Sprintf("已剥离私人 data/ 与配置（纯净产物 %d 个）", exeCount)
}

func (m *Manager) streamPackCmd(cmd *exec.Cmd) error {
	pipe, err := cmd.StdoutPipe()
	if err != nil {
		return err
	}
	cmd.Stderr = cmd.Stdout
	if err := cmd.Start(); err != nil {
		return err
	}
	sc := bufio.NewScanner(pipe)
	sc.Buffer(make([]byte, 0, 64*1024), 512*1024)
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		m.appendPackLog(line)
		lower := strings.ToLower(line)
		switch {
		case strings.Contains(lower, "analyzing"):
			m.setPackStage(0.42, "分析 Python 依赖树…")
		case strings.Contains(lower, "building pyz"):
			m.setPackStage(0.58, "压缩字节码归档 (PYZ)…")
		case strings.Contains(lower, "building pkg"):
			m.setPackStage(0.72, "打包内嵌前端与运行库 (PKG)…")
		case strings.Contains(lower, "building exe"):
			m.setPackStage(0.84, "生成单文件 EXE…")
		}
	}
	return cmd.Wait()
}

func (m *Manager) setPackStage(progress float64, stage string) {
	m.mu.Lock()
	if progress > m.pack.Progress {
		m.pack.Progress = progress
	}
	m.pack.Stage = stage
	cb := m.onChange
	m.mu.Unlock()
	if cb != nil {
		cb()
	}
}

func (m *Manager) failPack(msg string) {
	m.mu.Lock()
	m.pack.Running = false
	m.pack.Error = msg
	m.pack.Stage = "打包失败"
	cb := m.onChange
	m.mu.Unlock()
	m.appendPackLog("[error] " + msg)
	if cb != nil {
		cb()
	}
}

func (m *Manager) appendLog(line string) {
	if line == "" {
		return
	}
	m.mu.Lock()
	m.logs = append(m.logs, sanitizeLogLine(line))
	if len(m.logs) > m.maxLogs {
		m.logs = m.logs[len(m.logs)-m.maxLogs:]
	}
	cb := m.onChange
	m.mu.Unlock()
	if cb != nil {
		cb()
	}
}

func (m *Manager) appendPackLog(line string) {
	if line == "" {
		return
	}
	m.mu.Lock()
	m.packLogs = append(m.packLogs, sanitizeLogLine(line))
	if len(m.packLogs) > m.maxLogs {
		m.packLogs = m.packLogs[len(m.packLogs)-m.maxLogs:]
	}
	cb := m.onChange
	m.mu.Unlock()
	if cb != nil {
		cb()
	}
}

func sanitizeLogLine(line string) string {
	return service.Redact(line)
}

func resolveAvmPython() string {
	if py := bootstrap.VenvPython("avm"); py != "" {
		return py
	}
	if p, err := exec.LookPath("python"); err == nil {
		return p
	}
	if p, err := exec.LookPath("python3"); err == nil {
		return p
	}
	return ""
}

func findNewestAvmExe(distDir string) (string, error) {
	entries, err := os.ReadDir(distDir)
	if err != nil {
		return "", fmt.Errorf("未找到 dist 输出目录: %w", err)
	}
	type candidate struct {
		path string
		mod  time.Time
	}
	var list []candidate
	for _, e := range entries {
		if e.IsDir() {
			continue
		}
		name := e.Name()
		if strings.HasPrefix(strings.ToUpper(name), "AVM") && strings.HasSuffix(strings.ToLower(name), ".exe") {
			if info, err := e.Info(); err == nil {
				list = append(list, candidate{path: filepath.Join(distDir, name), mod: info.ModTime()})
			}
		}
	}
	if len(list) == 0 {
		return "", errors.New("dist 目录中未找到生成的 AVM-*.exe")
	}
	sort.Slice(list, func(i, j int) bool { return list[i].mod.After(list[j].mod) })
	return list[0].path, nil
}

func copyFileAndHash(src, dst string) (int64, string, error) {
	in, err := os.Open(src)
	if err != nil {
		return 0, "", err
	}
	defer in.Close()
	out, err := os.Create(dst)
	if err != nil {
		return 0, "", err
	}
	defer out.Close()
	h := sha256.New()
	n, err := io.Copy(io.MultiWriter(out, h), in)
	if err != nil {
		return 0, "", err
	}
	return n, hex.EncodeToString(h.Sum(nil)), out.Close()
}

func fileExists(p string) bool {
	info, err := os.Stat(p)
	return err == nil && !info.IsDir()
}
