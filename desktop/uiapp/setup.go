package uiapp

import (
	"path/filepath"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/spatial"
)

func renderToolChecks(c *ui.Context, pal Palette, t toolChecks) {
	if !t.checked {
		return
	}
	for _, check := range [...]struct {
		ok   bool
		hint string
	}{
		{t.ffmpeg, "缺少 FFmpeg · 视频转换和预览生成不可用"},
		{t.ffprobe, "缺少 FFprobe · 无法识别视频格式与时长"},
		{t.adb, "ADB 不可用 · 无法连接头显或安装 APK，请在「头显」页点击「修复并检测 ADB」"},
	} {
		if !check.ok {
			ui.Text(c, check.hint).FontSize(11.5).TextColor(pal.StatusWarn)
		}
	}
}

func (a *App) renderStorage(c *ui.Context, pal Palette, onboard bool) {
	models, cache, modelsLocked, cacheLocked := a.spatialManager.Storage()
	a.mu.Lock()
	starting := a.power[TabSpatial].pending == "启动中"
	a.mu.Unlock()
	ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(10).Children(func() {
		ui.Text(c, "存储位置").FontSize(12.5).FontWeight(600).TextColor(pal.TextPrimary)
		hint := "可选其他磁盘，将在所选文件夹下创建 ABPlayer 子目录，旧文件保留在原处"
		if starting || modelsLocked || cacheLocked {
			hint = "运行、下载期间或由环境变量指定的位置已锁定"
		}
		ui.Text(c, hint).FontSize(11).Grow(1).TextColor(pal.TextMuted).SingleLine().Tooltip(hint)
		if onboard && pillButton(c, "storage-accept", pal, nil, "使用这些位置", false, false) {
			a.mu.Lock()
			a.settings.StorageConfirmed = true
			a.saveAsyncLocked()
			a.mu.Unlock()
			a.invalidate()
		}
	})
	for _, item := range [...]struct {
		key, label, path string
		locked           bool
	}{
		{"models", "模型", models, modelsLocked}, {"cache", "3D 缓存", cache, cacheLocked},
	} {
		ui.Row(c).FillWidth().Gap(10).AlignItems(ui.Center).Children(func() {
			ui.Text(c, item.label).Width(82).FontSize(12).TextColor(pal.TextMuted)
			ui.Text(c, item.path).Grow(1).FontSize(11.5).TextColor(pal.TextSecondary).SingleLine().Tooltip(item.path)
			if pillButton(c, "storage-"+item.key, pal, iconFolder, "选择位置", false, starting || item.locked) {
				a.PickDirectory("选择"+item.label+"所在的磁盘或文件夹", func(p string) {
					a.setStorage(item.key, p, onboard)
				})
			}
		})
	}
}

func (a *App) setStorage(kind, parent string, onboard bool) {
	a.mu.Lock()
	_, _, modelsLocked, cacheLocked := a.spatialManager.Storage()
	if !filepath.IsAbs(parent) || a.power[TabSpatial].pending == "启动中" ||
		(kind == "models" && modelsLocked) || (kind == "cache" && cacheLocked) {
		a.mu.Unlock()
		a.setNotice("warn", "位置已锁定，未更改存储设置")
		return
	}
	// Dedicate a subdirectory to managed cache eviction even for drive roots.
	path := filepath.Join(parent, "ABPlayer", kind)
	switch kind {
	case "models":
		a.settings.SpatialModelsDir = path
	case "cache":
		a.settings.SpatialCacheDir = path
	default:
		a.mu.Unlock()
		return
	}
	if !onboard {
		a.settings.StorageConfirmed = true
	}
	a.diskCache = spatial.DiskCacheSummary{}
	a.spatialManager.Configure(a.settings)
	a.mu.Unlock()
	a.invalidate()
}
