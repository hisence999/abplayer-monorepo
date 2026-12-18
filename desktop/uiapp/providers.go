package uiapp

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/egoist/mygo"

	"ab-player-desktop/internal/adb"
)

func (a *App) setPluginSuccessLocked(status string) {
	a.extPluginOK = true
	a.extPluginStatus = status
	a.extPluginUntil = a.nowLocked().Add(headsetSuccessDuration)
}

// PickProviderAPKAndInstall opens a file chooser for a standalone media-source provider APK
// and installs it through adb.Client.InstallProviderAPK (without touching LastLocalAPK).
func (a *App) PickProviderAPKAndInstall() {
	a.mu.Lock()
	win, dev := a.win, a.primaryDeviceLocked()
	blocked := a.settings.Staging() || dev == nil || a.apkBusy || a.pushBusy || a.extPluginBusy
	a.mu.Unlock()
	if blocked {
		return
	}
	go func() {
		paths, err := a.openDialog(mygo.OpenDialogOptions{
			Parent: win,
			Title:  "选择第三方媒体源插件 APK 安装到头显",
			Filters: []mygo.FileFilter{
				{Name: "Android 插件安装包", Extensions: []string{"apk"}},
			},
		})
		if err != nil {
			a.setNotice("err", "选择插件安装包失败："+err.Error())
			return
		}
		if len(paths) == 0 {
			return
		}
		a.installProviderAPK(paths[0], dev.Serial)
	}()
}

func (a *App) installProviderAPK(apkPath, expectedSerial string) {
	a.mu.Lock()
	if a.settings.Staging() || a.apkBusy || a.pushBusy || a.extPluginBusy {
		a.mu.Unlock()
		return
	}
	dev := a.primaryDeviceLocked()
	if expectedSerial != "" && (dev == nil || dev.Serial != expectedSerial) {
		a.mu.Unlock()
		a.setNotice("warn", "头显已变化，已取消插件安装")
		return
	}
	if dev == nil {
		a.mu.Unlock()
		a.setNotice("warn", "请先通过数据线连接头显")
		return
	}
	serial := dev.Serial
	client := a.adbClient
	a.extPluginBusy = true
	a.extPluginOK = false
	a.extPluginStatus = "正在校验并安装插件 APK…"
	a.mu.Unlock()
	a.invalidate()

	go func() {
		info, err := client.InstallProviderAPK(context.Background(), serial, apkPath, func(line string) {
			a.mu.Lock()
			a.extPluginStatus = line
			a.mu.Unlock()
			a.invalidate()
		})
		a.mu.Lock()
		a.extPluginBusy = false
		if err != nil {
			a.extPluginOK = false
			a.extPluginStatus = err.Error()
			a.mu.Unlock()
			a.setNotice("err", err.Error())
			a.invalidate()
			return
		}
		a.setPluginSuccessLocked(fmt.Sprintf("已安装插件「%s」v%s (%d)", info.Label, info.VersionName, info.VersionCode))
		a.mu.Unlock()
		a.setNotice("ok", fmt.Sprintf("已安装插件「%s」，打开或切回 ABPlayer 片库即可发现", info.Label))
		a.RefreshInstalledProviders()
	}()
}

// RefreshInstalledProviders queries standalone MEDIA_PROVIDER APKs currently installed on the headset.
func (a *App) RefreshInstalledProviders() {
	a.mu.Lock()
	dev := a.primaryDeviceLocked()
	if dev == nil || a.settings.Staging() {
		a.extProviders = nil
		a.extProvidersSerial = ""
		a.extProvidersBusy = false
		a.extProvidersErr = ""
		a.mu.Unlock()
		a.invalidate()
		return
	}
	if a.extProvidersBusy {
		a.mu.Unlock()
		return
	}
	serial := dev.Serial
	client := a.adbClient
	a.extProvidersBusy = true
	a.extProvidersErr = ""
	a.mu.Unlock()
	a.invalidate()

	go func() {
		ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
		defer cancel()
		list, err := client.ListInstalledProviders(ctx, serial)
		a.mu.Lock()
		a.extProvidersBusy = false
		cur := a.primaryDeviceLocked()
		if cur == nil || cur.Serial != serial {
			a.extProviders = nil
			a.extProvidersSerial = ""
			a.extProvidersErr = ""
			a.mu.Unlock()
			a.invalidate()
			return
		}
		if err != nil {
			a.extProvidersErr = "读取已安装插件失败：" + err.Error()
		} else {
			a.extProviders = list
			a.extProvidersSerial = serial
			a.extProvidersErr = ""
		}
		a.mu.Unlock()
		a.invalidate()
	}()
}

// OpenProviderAuth launches a registered provider's optional 2D login activity on the headset
// with AUTO_RELAY enabled, forwards its ephemeral port over USB to 127.0.0.1, and opens the browser.
func (a *App) OpenProviderAuth(packageID, label string) {
	pkg := strings.TrimSpace(packageID)
	if !adb.IsValidPackageID(pkg) || adb.IsReservedAppPackage(pkg) {
		return
	}
	a.mu.Lock()
	dev := a.primaryDeviceLocked()
	if a.settings.Staging() || dev == nil || a.apkBusy || a.pushBusy || a.extPluginBusy {
		a.mu.Unlock()
		return
	}
	serial := dev.Serial
	client := a.adbClient
	openURL := a.openURL
	display := strings.TrimSpace(label)
	if display == "" {
		display = pkg
	}
	a.extPluginBusy = true
	a.extPluginOK = false
	a.extPluginStatus = "正在拉起「" + display + "」跨屏登录页…"
	a.mu.Unlock()
	a.invalidate()

	go func() {
		ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
		defer cancel()
		localPort, err := client.OpenProviderAuthRelay(ctx, serial, pkg)
		a.mu.Lock()
		a.extPluginBusy = false
		if err != nil {
			a.extPluginOK = false
			a.extPluginStatus = err.Error()
			a.mu.Unlock()
			a.setNotice("err", err.Error())
			a.invalidate()
			return
		}
		prevSerial, prevPort := a.extRelaySerial, a.extRelayLocalPort
		a.extRelaySerial = serial
		a.extRelayLocalPort = localPort
		url := fmt.Sprintf("http://127.0.0.1:%d", localPort)
		a.setPluginSuccessLocked(fmt.Sprintf("已在浏览器打开 %s（请保持 USB 连接，查看头显 4 位 PIN）", url))
		a.mu.Unlock()
		if prevPort > 0 && (prevSerial != serial || prevPort != localPort) {
			rmCtx, rmCancel := context.WithTimeout(context.Background(), 4*time.Second)
			_ = client.ForwardRemove(rmCtx, prevSerial, prevPort)
			rmCancel()
		}
		if openURL != nil {
			openURL(url)
		}
		a.setNotice("ok", fmt.Sprintf("已通过 USB 转发打开「%s」登录页，请查看头显上的 4 位 PIN", display))
		a.invalidate()
	}()
}

// UninstallProvider removes a registered standalone media-source provider APK from the headset.
func (a *App) UninstallProvider(packageID, label string) {
	pkg := strings.TrimSpace(packageID)
	if !adb.IsValidPackageID(pkg) || adb.IsReservedAppPackage(pkg) {
		return
	}
	a.mu.Lock()
	dev := a.primaryDeviceLocked()
	if a.settings.Staging() || dev == nil || a.apkBusy || a.pushBusy || a.extPluginBusy {
		a.mu.Unlock()
		return
	}
	serial := dev.Serial
	client := a.adbClient
	display := strings.TrimSpace(label)
	if display == "" {
		display = pkg
	}
	a.extPluginBusy = true
	a.extPluginOK = false
	a.extPluginStatus = "正在卸载插件 " + display + "…"
	a.mu.Unlock()
	a.invalidate()

	go func() {
		ctx, cancel := context.WithTimeout(context.Background(), 40*time.Second)
		defer cancel()
		err := client.UninstallProviderAPK(ctx, serial, pkg)
		a.mu.Lock()
		a.extPluginBusy = false
		if err != nil {
			a.extPluginOK = false
			a.extPluginStatus = err.Error()
			a.mu.Unlock()
			a.setNotice("err", err.Error())
			a.invalidate()
			return
		}
		a.setPluginSuccessLocked("已卸载插件「" + display + "」")
		a.mu.Unlock()
		a.setNotice("info", "已卸载插件「"+display+"」")
		a.RefreshInstalledProviders()
	}()
}
