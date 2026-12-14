package uiapp

import (
	"fmt"
	"time"

	"github.com/egoist/mygo/ui"
)

type topDockItem struct {
	tab   NavTab
	icon  *ui.SVG
	label string
}

var topDockItems = []topDockItem{
	{tab: TabPCFolders, icon: iconFolder, label: "PC 文件夹"},
	{tab: TabAvm, icon: iconAvm, label: "AVM 片匣"},
	{tab: TabSync, icon: iconQuest, label: "头显"},
	{tab: TabSpatial, icon: iconModel, label: "3D 转换"},
	{tab: TabCache, icon: iconCache, label: "缓存管理"},
}

func dockIndex(tab NavTab) int {
	for i, it := range topDockItems {
		if it.tab == tab {
			return i
		}
	}
	return 0
}

// renderTopDock keeps navigation centered between headset status and actions.
func (a *App) renderTopDock(c *ui.Context, pal Palette) {
	a.mu.Lock()
	activeTab := a.tab
	settingsOpen := a.settingsOpen
	spatialOn := a.spatialOnline
	avmOn := a.avmOnline
	questDev := a.primaryDeviceLocked()
	questOn := questDev != nil
	ws := a.wirelessStateLocked()
	wirelessReady := ws.ready
	questLabel := a.headsetStatusLocked()
	if ws.active {
		questLabel = "局域网在线"
	} else if wirelessReady {
		questLabel = "无线待命"
	}
	canInstall := questOn && !a.apkBusy && !a.pushBusy
	if a.apkBusy {
		questLabel = "安装中…"
	}
	pushBusy := a.pushBusy
	pending3D := a.settings.SpatialSyncPending && a.sameLibraryLocked()
	activeJobs := a.queue.animating
	a.mu.Unlock()
	width, _ := c.Size()
	// Reserve the right controls even when the APK action is hidden. At the
	// minimum window width the brand gives up space before the labels crowd.
	const itemH, maxItemW, gapW = float32(32), float32(104), float32(2)
	const barPad, trackPad = float32(15), float32(3)
	n := float32(len(topDockItems))
	available := width - 2*barPad - 16 - 2*trackPad - (n-1)*gapW
	controlsW := min(float32(214), max(float32(178), (available-n*maxItemW)/2))
	brandW := min(controlsW, max(float32(140), available-controlsW-88*n))
	itemW := min(maxItemW, (available-brandW-controlsW)/n)

	ui.Row(c.Key("top-dock-bar")).
		FillWidth().
		Height(56).
		Padding(8, barPad, 6, barPad).
		AlignItems(ui.Center).
		DragWindow().
		Children(func() {
			ui.Row(c.Key("top-brand")).Width(brandW).AlignItems(ui.Center).Children(func() {
				qCol := pal.StatusIdle
				if questOn || wirelessReady {
					qCol = pal.StatusOK
				}
				qPill := ui.ButtonBase(c.Key("top-quest-pill")).
					Height(39).Grow(1).
					Padding(0, 9).
					Gap(6).
					Radius(12).
					AlignItems(ui.Center).
					Cursor(ui.CursorPointer).
					Tooltip("头显 " + questLabel + " · 进入头显页安装与同步")
				hov := clamp01(qPill.AnimateTo("hov", boolFloat(qPill.Hovered()), hoverEase))
				qPill.Draw(func(p *ui.Painter, r ui.Rect) {
					if hov > 0.01 {
						p.Fill(r, pal.HoverFill.Alpha(float32(pal.HoverFill.A)/255.0*hov), 12)
					}
				})
				qPill.Children(func() {
					ui.Image(c, brandDesktopSVG).Size(24, 24)
					ui.Column(c).Grow(1).Gap(1).Children(func() {
						ui.Text(c, "ABPlayer").FontSize(12.5).FontWeight(600).TextColor(pal.TextPrimary).SingleLine()
						ui.Row(c).AlignItems(ui.Center).Gap(5).Children(func() {
							ui.Box(c).Size(6, 6).Draw(func(p *ui.Painter, r ui.Rect) {
								p.Fill(r, qCol, 3)
							})
							ui.Text(c, questLabel).FontSize(10.5).TextColor(pal.TextSecondary).SingleLine()
						})
					})
				})
				if qPill.Clicked() {
					a.switchTab(TabSync)
				}
			})

			ui.Spacer(c)

			dockTrack := ui.Row(c.Key("top-dock-track")).
				Height(itemH + 2*trackPad).
				Padding(trackPad).
				Gap(gapW).
				Radius(12).
				AlignItems(ui.Center).
				Background(pal.DockBg)

			pillX := dockTrack.AnimateTo("dock-x", float32(dockIndex(activeTab))*(itemW+gapW), springDock)
			dockTrack.Draw(func(p *ui.Painter, r ui.Rect) {
				px := float32(int(r.X + trackPad + pillX + 0.5))
				pill := ui.Rect{X: px, Y: r.Y + trackPad, W: itemW, H: itemH}
				p.Shadow(pill, 9, 0, 1, 4, 0, pal.DockShadow)
				p.Fill(pill, pal.DockPill, 9)
				p.Stroke(pill, pal.DockPillEdge, 9, 1)
			})

			dockTrack.Children(func() {
				for _, it := range topDockItems {
					selected := it.tab == activeTab
					var dot ui.Color
					var pulse bool
					switch it.tab {
					case TabSpatial:
						if spatialOn {
							dot = pal.StatusOK
						}
					case TabPCFolders, TabAvm:
						if avmOn {
							dot = pal.StatusOK
						}
					case TabSync:
						if pushBusy {
							dot, pulse = pal.Accent, animate(c, true)
						} else if pending3D {
							dot = pal.Accent
						} else if questOn || wirelessReady {
							dot = pal.StatusOK
						}
					case TabCache:
						if activeJobs {
							dot, pulse = pal.Accent, animate(c, true)
						} else if spatialOn {
							dot = pal.StatusOK
						}
					}

					cell := ui.ButtonBase(c.Key(fmt.Sprintf("tdock-%d", it.tab))).
						Label(it.label).
						Width(itemW).
						Height(itemH).
						Gap(4).
						Radius(9).
						Center().
						Cursor(ui.CursorPointer)

					if pulse {
						c.After(50 * time.Millisecond)
					}
					nowMs := c.Now().UnixMilli()
					cell.Draw(func(p *ui.Painter, r ui.Rect) {
						if dot.A > 0 {
							dx := r.X + r.W - 8
							dy := r.Y + 5
							if pulse {
								k := float32(nowMs%1600) / 1600.0
								p.Fill(ui.Rect{X: dx - 2 - k*2.5, Y: dy - 2 - k*2.5, W: 8 + k*5, H: 8 + k*5}, dot.Alpha(0.30*(1-k)), 6)
							}
							p.Fill(ui.Rect{X: dx, Y: dy, W: 4.5, H: 4.5}, dot, 2.25)
						}
					})

					fg := pal.TextSecondary
					weight := 500
					if selected {
						fg, weight = pal.Accent, 600
					} else if cell.Hovered() {
						fg = pal.TextPrimary
					}
					cell.Children(func() {
						ui.Icon(c, it.icon).Size(14, 14).TextColor(fg)
						ui.Text(c, it.label).FontSize(12).FontWeight(weight).SingleLine().TextColor(fg)
					})
					if cell.Clicked() {
						a.switchTab(it.tab)
					}
				}
			})

			ui.Spacer(c)

			ui.Row(c.Key("top-right-ctrls")).Width(controlsW).Justify(ui.End).Gap(4).AlignItems(ui.Center).Children(func() {
				if canInstall && iconGhostButton(c, "top-install", pal, iconApk, "选择 APK 安装到当前头显", pal.Accent, false) {
					a.PickLocalAPKAndInstall()
				}
				if iconGhostButton(c, "top-settings", pal, iconGear, "设置", pal.Accent, settingsOpen) {
					a.ToggleSettings()
				}
				ui.Box(c).Width(1).Height(14).Background(pal.Divider).Margin(0, 4)
				a.renderWindowControls(c, pal)
			})
		})
}

func (a *App) renderWindowControls(c *ui.Context, pal Palette) {
	a.mu.Lock()
	w := a.win
	a.mu.Unlock()
	if iconGhostButton(c, "win-min", pal, iconMin, "最小化", pal.TextPrimary, false) && w != nil {
		w.Minimize()
	}
	if iconGhostButton(c, "win-max", pal, iconMax, "最大化 / 还原", pal.TextPrimary, false) && w != nil {
		if w.IsMaximized() {
			w.Unmaximize()
		} else {
			w.Maximize()
		}
	}
	closeTip := "关闭"
	if a.ShouldCloseToTray() {
		closeTip = "最小化到托盘"
	}
	if iconGhostButton(c, "win-close", pal, iconClose, closeTip, pal.StatusErr, false) && w != nil {
		w.Close()
	}
}
