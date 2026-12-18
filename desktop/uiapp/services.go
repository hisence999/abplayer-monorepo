package uiapp

import (
	"context"
	"errors"
	"fmt"
	"net"
	"os/exec"
	"path/filepath"
	"reflect"
	"strings"
	"sync"
	"time"

	"github.com/egoist/mygo"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/avm"
	"ab-player-desktop/internal/bootstrap"
	"ab-player-desktop/internal/config"
	"ab-player-desktop/internal/service"
	"ab-player-desktop/internal/spatial"
)

func matchesLibrary(cfg config.Settings, h avm.HealthInfo) bool {
	return h.OK && config.ValidUUID(h.LibraryID) &&
		(!cfg.Staging() || h.LibraryID == cfg.StagingID && h.BindScope == "loopback") &&
		filepath.IsAbs(cfg.AvmDbPath) && strings.EqualFold(filepath.Clean(h.DBPath), filepath.Clean(cfg.AvmDbPath))
}

func (a *App) localAvmOriginLocked() string {
	return fmt.Sprintf("http://%s:%d", a.activeLANIPLocked(), a.settings.AvmPort)
}

func (a *App) clearAvmInfoLocked() {
	a.avmInfo = avm.ServerInfo{}
	a.avmInfoOrigin = ""
	a.revealToken = false
}

// Statistics are heavier than /health. Request them only on entering the
// library, a change of identity while there, or an explicit refresh.
func (a *App) refreshMovieCount() {
	a.mu.Lock()
	if a.tab != TabAvm || a.onboardingActiveLocked() || !a.avmOnline || !matchesLibrary(a.settings, a.avmHealth) {
		a.mu.Unlock()
		return
	}
	a.avmStatsGeneration++
	gen, identity := a.avmStatsGeneration, a.avmHealth
	a.mu.Unlock()
	ctx, cancel := context.WithTimeout(context.Background(), 4*time.Second)
	defer cancel()
	count, err := a.avmManager.MovieCount(ctx)
	a.mu.Lock()
	if gen != a.avmStatsGeneration || !a.avmOnline || a.avmHealth != identity || !matchesLibrary(a.settings, identity) {
		a.mu.Unlock()
		return
	}
	a.avmMovies = nil
	if err == nil {
		a.avmMovies = &count
	}
	a.mu.Unlock()
	a.invalidate()
}

// Explicit pairing checks wait for both probes. Each service publishes its
// own result immediately, independently of the other service's deadline.
func (a *App) refreshBindings(parent context.Context, force bool) {
	var probes sync.WaitGroup
	probes.Go(func() { a.refreshAVM(parent, force) })
	probes.Go(func() { a.refreshSpatial(parent) })
	probes.Wait()
}

// Only health is polled periodically. /server/info contains credentials and
// is fetched on transitions, entry to the sync screen and before pairing.
func (a *App) refreshAVM(parent context.Context, force bool) {
	a.avmProbeMu.Lock()
	defer a.avmProbeMu.Unlock()
	if parent.Err() != nil {
		return
	}
	a.mu.Lock()
	cfg, origin := a.settings, a.localAvmOriginLocked()
	prev, prevOrigin, wasOnline := a.avmHealth, a.avmInfoOrigin, a.avmOnline
	a.mu.Unlock()
	ctx, cancel := context.WithTimeout(parent, 1500*time.Millisecond)
	h, err := a.avmManager.Probe(ctx)
	cancel()
	online := err == nil && h.OK
	refresh := force || !wasOnline || prev.LibraryID != h.LibraryID || prev.DBPath != h.DBPath || prevOrigin != origin
	var info avm.ServerInfo
	if online && refresh && matchesLibrary(cfg, h) {
		infoCtx, done := context.WithTimeout(parent, 4*time.Second)
		if result, e := a.avmManager.ServerInfo(infoCtx); e == nil && result.Port == cfg.AvmPort {
			info = result
		}
		done()
	}
	a.mu.Lock()
	if parent.Err() != nil || cfg.AvmPort != a.settings.AvmPort || cfg.AvmDir != a.settings.AvmDir || cfg.AvmDbPath != a.settings.AvmDbPath || a.localAvmOriginLocked() != origin {
		a.mu.Unlock()
		return
	}
	changed := a.avmOnline != online || a.avmHealth != h
	identityChanged := wasOnline != online || prev.LibraryID != h.LibraryID || prev.DBPath != h.DBPath
	if identityChanged {
		a.avmStatsGeneration++
		a.avmMovies = nil
		librarySwitched := online && prev.LibraryID != "" && (prev.LibraryID != h.LibraryID || prev.DBPath != h.DBPath)
		if librarySwitched && !a.pushBusy && a.lastAck.Results.Avm.Requested {
			a.cancelPairingLocked()
			a.pushStatus = ""
		}
	}
	needCount := identityChanged && online && a.tab == TabAvm && !a.onboardingActiveLocked()
	a.avmOnline = online
	a.avmHealth = h
	if !online || !matchesLibrary(cfg, h) {
		changed = changed || a.avmInfoOrigin != "" || a.revealToken
		a.clearAvmInfoLocked()
	} else if refresh {
		changed = changed || a.avmInfoOrigin != origin || !reflect.DeepEqual(a.avmInfo, info)
		a.avmInfo = info
		a.avmInfoOrigin = origin
	}
	a.mu.Unlock()
	if changed {
		a.invalidate()
	}
	if needCount {
		go a.refreshMovieCount()
	}
}

func (a *App) refreshSpatial(parent context.Context) {
	a.spatialProbeMu.Lock()
	defer a.spatialProbeMu.Unlock()
	if parent.Err() != nil {
		return
	}
	a.mu.Lock()
	sc, dir := a.spatialClient, a.settings.SpatialDir
	a.mu.Unlock()
	var sh spatial.HealthResponse
	var err error
	if !config.IsPicoTest() || a.spatialManager.ManagedRunning() {
		ctx, cancel := context.WithTimeout(parent, 2500*time.Millisecond)
		sh, err = sc.Health(ctx)
		cancel()
	}
	a.mu.Lock()
	if parent.Err() != nil || sc != a.spatialClient || dir != a.settings.SpatialDir {
		a.mu.Unlock()
		return
	}
	if config.IsPicoTest() && !a.spatialManager.ManagedRunning() {
		sh = spatial.HealthResponse{}
	}
	online := err == nil && sh.OK
	changed := a.spatialOnline != online || !reflect.DeepEqual(a.spatialHealth, sh)
	if !online || a.spatialHealth.AvmLibraryID != sh.AvmLibraryID {
		changed = changed || len(a.queue.items) != 0
		a.queue = queueSnapshot{}
		a.spatialCache = spatial.CacheUsage{}
		if changed {
			a.fpsHistory = make([]float64, len(a.fpsHistory))
		}
	}
	a.spatialOnline = online
	a.spatialHealth = sh
	a.spatialManager.Observe(online)
	a.mu.Unlock()
	if changed {
		a.invalidate()
	}
}

func (a *App) sameLibraryLocked() bool {
	h := a.spatialHealth
	return a.avmOnline && matchesLibrary(a.settings, a.avmHealth) && a.spatialOnline &&
		h.AvmLibraryMatch && h.AvmLibraryID == a.avmHealth.LibraryID &&
		strings.EqualFold(filepath.Clean(h.AvmDBPath), filepath.Clean(a.settings.AvmDbPath))
}

func (a *App) serviceWarningLocked() string {
	switch {
	case a.avmOnline && !matchesLibrary(a.settings, a.avmHealth):
		return "AVM 片匣身份或路径与设置不一致，已暂停连接同步"
	case a.avmOnline && !a.settings.Staging() && a.avmHealth.BindScope != "lan":
		return "AVM 片匣服务未监听局域网地址，请重启服务后再同步"
	case a.spatialOnline && !a.sameLibraryLocked():
		return "PC 3D 转换与 AVM 片匣未绑定同一数据库，已暂停连接同步"
	}
	return ""
}

func (a *App) stopService(owner service.Ownership, port int, stop func() error) error {
	if owner == service.Managed {
		return stop()
	}
	if owner != service.External {
		return errors.New("服务归属已变化，请刷新")
	}
	if config.IsPicoTest() {
		return errors.New("PICO 测试版不能停止外部服务")
	}
	a.mu.Lock()
	win := a.win
	a.mu.Unlock()
	return adb.StopListeningService(context.Background(), port, func(detail string) bool {
		result, err := mygo.Dialog.Message(mygo.MessageOptions{
			Parent: win, Type: mygo.MessageWarning, Title: "停止外部服务",
			Message: "确认强制停止此外部服务？", Detail: detail + "\n此进程由其他程序启动。未完成的任务会中断。",
			Buttons: []string{"取消", "停止外部服务"}, DefaultButton: 0, CancelButton: 0, DestructiveButtons: []int{1},
		})
		if err != nil || result.Button != 1 {
			return false
		}
		a.mu.Lock()
		defer a.mu.Unlock()
		select {
		case <-a.stopCh:
			return false
		default:
		}
		return (port == a.settings.SpatialPort && a.spatialManager.Ownership() == service.External) ||
			(port == a.settings.AvmPort && a.avmManager.Ownership() == service.External)
	})
}

func (a *App) writableSpatial() *spatial.Client {
	client, _ := a.spatialTarget()
	return client
}

func (a *App) spatialTarget() (*spatial.Client, string) {
	a.mu.Lock()
	select {
	case <-a.stopCh:
		a.mu.Unlock()
		return nil, ""
	default:
	}
	ok := a.spatialManagedRunning() && a.sameLibraryLocked()
	client, library := a.spatialClient, a.avmHealth.LibraryID
	a.mu.Unlock()
	if !ok {
		a.setNotice("warn", "请先启动托管的 PC 3D 转换服务并核对 AVM 片匣")
		return nil, ""
	}
	return client, library
}

func (a *App) validLANLocked() bool {
	ip := net.ParseIP(a.activeLANIPLocked())
	return ip != nil && !ip.IsLoopback() && !ip.IsUnspecified()
}

type toolChecks struct {
	checked, adb, ffmpeg, ffprobe bool
}

func inspectTools(adbAvailable bool) toolChecks {
	has := func(name string) bool { _, err := exec.LookPath(name); return err == nil }
	return toolChecks{checked: true, adb: adbAvailable, ffmpeg: has(bootstrap.MediaTool("ffmpeg")), ffprobe: has(bootstrap.MediaTool("ffprobe"))}
}

type powerAction struct {
	pending, failure string
	launched         bool
}

type powerView struct {
	stage, button, detail string
	owner                 service.Ownership
	locked, running       bool
}

func powerState(action powerAction, rt bootstrap.Progress, owner service.Ownership, online bool, health spatial.HealthResponse) powerView {
	v := powerView{stage: "已停止", button: "启动", owner: owner, running: owner == service.Managed || online}
	if v.running {
		v.button = "停止"
	}
	switch {
	case action.pending == "停止中":
		v.stage, v.locked = action.pending, true
	case rt.Active && !v.running:
		v.stage, v.locked = "准备环境", true
	case action.pending != "":
		v.stage, v.locked = action.pending, true
	case health.EngineState == "error" || health.EngineState != "" && !health.WorkerAlive:
		v.stage = "失败"
		v.detail = "引擎初始化失败，请查看日志"
		if !health.WorkerAlive {
			v.detail = "转换工作线程已停止，请重启服务"
		}
	case health.EngineState == "warming":
		v.stage, v.locked = "GPU 预热", true
	case online:
		v.stage = "就绪"
	case owner == service.Managed:
		v.stage, v.locked = "启动中", true
	case action.failure != "" || rt.Error != "" || action.launched:
		v.stage, v.button = "失败", "重试"
		v.detail = action.failure
		if v.detail == "" {
			v.detail = rt.Error
		}
		if v.detail == "" {
			v.detail = "进程已退出，请查看日志"
		}
	}
	if v.locked {
		v.button = v.stage
	}
	return v
}

func (a *App) powerLocked(tab NavTab) powerView {
	if tab == TabAvm {
		return powerState(a.power[tab], a.runtimeManager.ServiceStatus("avm"), a.avmManager.Ownership(), a.avmOnline, spatial.HealthResponse{})
	}
	return powerState(a.power[tab], a.runtimeManager.ServiceStatus("spatial"), a.spatialManager.Ownership(), a.spatialOnline, a.spatialHealth)
}

// Recheck the displayed intent before the goroutine starts. A late health
// reply must never turn a click on Start into a Stop.
func (a *App) toggleService(tab NavTab, shown powerView) {
	a.mu.Lock()
	v := a.powerLocked(tab)
	if shown.locked || v.locked || v.running != shown.running || v.owner != shown.owner {
		a.mu.Unlock()
		return
	}
	if tab == TabAvm && !v.running && a.settings.LibraryDisabled {
		a.settings.LibraryDisabled = false
		a.saveAsyncLocked()
	}
	if tab == TabSpatial {
		a.gpuProfilePending = false
	}
	cfg := a.settings
	action := &a.power[tab]
	action.pending = "启动中"
	if v.running {
		action.pending = "停止中"
	}
	a.mu.Unlock()
	a.invalidate()
	go func() {
		var err error
		if v.running {
			if tab == TabAvm {
				err = a.stopService(v.owner, cfg.AvmPort, a.avmManager.Stop)
			} else {
				err = a.stopService(v.owner, cfg.SpatialPort, a.spatialManager.Stop)
			}
			if err == nil {
				time.Sleep(400 * time.Millisecond)
				if tab == TabAvm {
					a.refreshAVM(context.Background(), false)
				} else {
					a.pollSpatialOnce()
				}
			}
		} else if extracted, unpackErr := unpackService(cfg, tab); unpackErr != nil {
			err = unpackErr
		} else {
			if tab == TabAvm {
				err = a.avmManager.Start(cfg)
			} else {
				if extracted {
					go a.spatialManager.RefreshModels()
				}
				h, probeErr := a.avmManager.Probe(context.Background())
				if probeErr != nil || !matchesLibrary(cfg, h) {
					err = errors.New("请先启动电脑共享服务（PC 文件夹 / AVM 片匣），并核对配置的数据库路径")
				} else {
					err = a.spatialManager.Start(cfg, h.LibraryID)
				}
			}
		}
		a.mu.Lock()
		action.pending = ""
		if err == nil {
			action.failure, action.launched = "", !v.running
		} else if !v.running {
			action.failure = err.Error()
		}
		a.mu.Unlock()
		if err != nil && !errors.Is(err, context.Canceled) {
			a.setNotice("err", err.Error())
		} else {
			a.invalidate()
		}
	}()
}
