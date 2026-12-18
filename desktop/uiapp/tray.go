package uiapp

import (
	"fmt"

	"ab-player-desktop/internal/service"
)

// TraySnapshot holds a point-in-time summary for the Windows notification area
// tooltip and right-click menu.
type TraySnapshot struct {
	AvmRunning     bool
	SpatialRunning bool
	AvmLine        string
	SpatialLine    string
	QuestLine      string
	ToolTip        string
}

// IsStaging reports whether the desktop is running in isolated staging mode.
func (a *App) IsStaging() bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	return a.settings.Staging()
}

// SetTrayActive records whether a native system tray icon is active.
// Closing to tray is never allowed when no tray icon exists to restore the window.
func (a *App) SetTrayActive(active bool) {
	a.mu.Lock()
	a.trayActive = active
	a.mu.Unlock()
}

// SetQuitHandler registers the host callback that tears down the tray and quits the app.
func (a *App) SetQuitHandler(fn func()) {
	a.mu.Lock()
	a.quitHandler = fn
	a.mu.Unlock()
}

// RequestQuit fully exits the application and stops managed background services.
func (a *App) RequestQuit() {
	a.mu.Lock()
	fn := a.quitHandler
	win := a.win
	a.mu.Unlock()
	if fn != nil {
		fn()
		return
	}
	a.Shutdown()
	if win != nil {
		win.Close()
	}
}

// ShouldCloseToTray reports whether clicking the window close button should hide
// the window to the system tray instead of stopping background services and exiting.
func (a *App) ShouldCloseToTray() bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	if !a.trayActive || a.settings.Staging() || !a.settings.CloseToTray {
		return false
	}
	if a.settings.OnboardingDone {
		return true
	}
	// During first-run onboarding, only hide to tray if a managed service is already running.
	return a.avmManager.Ownership() == service.Managed || a.spatialManager.Ownership() == service.Managed || a.avmOnline || a.spatialOnline
}

// TraySnapshot returns live service and headset status lines for the system tray menu.
func (a *App) TraySnapshot() TraySnapshot {
	a.mu.Lock()
	defer a.mu.Unlock()
	avmOn := a.avmOnline
	spatialOn := a.spatialOnline
	avmPort := a.settings.AvmPort
	spatialPort := a.settings.SpatialPort
	dev := a.primaryDeviceLocked()
	ws := a.wirelessStateLocked()

	snap := TraySnapshot{
		AvmRunning:     avmOn,
		SpatialRunning: spatialOn,
		AvmLine:        "电脑共享服务：未启动",
		SpatialLine:    "PC 3D 转换：未启动",
		ToolTip:        "ABPlayer Desktop",
	}
	if avmOn {
		snap.AvmLine = fmt.Sprintf("电脑共享服务：运行中 (:%d)", avmPort)
	}
	if spatialOn {
		snap.SpatialLine = fmt.Sprintf("PC 3D 转换：运行中 (:%d)", spatialPort)
	}
	switch {
	case dev != nil:
		snap.QuestLine = fmt.Sprintf("头显：%s · USB 已连接", dev.DisplayModel())
	case ws.active && ws.peerIP != "":
		snap.QuestLine = fmt.Sprintf("头显：局域网在线 (%s)", ws.peerIP)
	case ws.ready:
		snap.QuestLine = "头显：无线待命"
	}
	switch {
	case avmOn && spatialOn:
		snap.ToolTip = "ABPlayer Desktop · 电脑共享与 3D 服务运行中"
	case avmOn:
		snap.ToolTip = "ABPlayer Desktop · 电脑共享服务运行中"
	case spatialOn:
		snap.ToolTip = "ABPlayer Desktop · PC 3D 转换服务运行中"
	}
	return snap
}
