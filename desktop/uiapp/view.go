package uiapp

import (
	"fmt"
	"strings"

	"github.com/egoist/mygo/ui"
)

// renderRoot composes the flat white window: top navigation, the active page
// and the optional settings sheet. Until the first-run guide is finished it
// takes the whole window instead.
func (a *App) renderRoot(c *ui.Context) {
	background := c.WindowHidden() || !c.WindowActive()
	a.mu.Lock()
	a.background = background
	onboarding := a.onboardingActiveLocked()
	pending3D := a.settings.SpatialSyncPending && !onboarding && a.tab != TabSync
	ready3D := pending3D && a.sameLibraryLocked()
	if !a.settings.SpatialSyncPending {
		a.pendingSpatialModal = false
		a.pendingSpatialSyncTried = false
	} else if pending3D && ready3D && !a.pendingSpatialPrompted {
		a.pendingSpatialPrompted = true
		a.pendingSpatialModal = true
		a.pendingSpatialSyncTried = false
	}
	settingsOpen := a.settingsOpen && !onboarding
	syncPickerOpen := a.syncPicker.open && a.tab == TabSync && !onboarding && !settingsOpen && !a.pushBusy
	showPending3DModal := a.pendingSpatialModal && pending3D && ready3D && !settingsOpen && !syncPickerOpen
	dev := a.primaryDeviceLocked()
	questOn := dev != nil
	apkBusy := a.apkBusy
	pushBusy := a.pushBusy
	canSuggestMirror := !settingsOpen && !onboarding && !a.settings.Staging() && !a.settings.DownloadMirror
	desktopUpdate := !onboarding && !settingsOpen && a.tab != TabSync && !a.desktopUpdateDismissed && a.desktopUpdateAvailableLocked()
	desktopRemoteVer, desktopReleaseURL := "", ""
	if desktopUpdate {
		desktopRemoteVer = a.releaseInfo.DesktopAsset.Version
		desktopReleaseURL = a.releaseInfo.HTMLURL
	}
	notice := a.notice
	noticeKind := a.noticeKind
	warning := a.serviceWarningLocked()
	if a.settings.Staging() && warning == "" {
		warning = "隔离验收 · 仅本机访问 · 头显需通过 ADB 反向转发 28770 和 28790"
	}
	noticeLeft := a.noticeUntil.Sub(c.Now())
	a.mu.Unlock()

	pal := NewPalette()
	c.SetTheme(pal.Theme)
	c.Root().Background(pal.Canvas)

	root := ui.Column(c.Key("abp-root")).Fill().Background(pal.Canvas).TextColor(pal.TextPrimary)
	root.Children(func() {
		if onboarding {
			a.renderOnboarding(c, pal)
			return
		}
		a.renderTopDock(c, pal)
		if desktopUpdate {
			ui.Row(c.Key("desktop-update-hint")).FillWidth().Justify(ui.Center).AlignItems(ui.Center).Gap(10).Padding(3, 12).Children(func() {
				ui.Text(c, fmt.Sprintf("主应用有新版（%s），请前往 GitHub 下载新 EXE 覆盖安装", desktopRemoteVer)).FontSize(12).TextColor(pal.StatusWarn)
				if desktopReleaseURL != "" {
					if pillButton(c, "desktop-update-open", pal, iconExternal, "前往 GitHub", false, false) {
						a.openExternal(desktopReleaseURL)
					}
				}
				if iconGhostButton(c, "desktop-update-dismiss", pal, iconClose, "关闭更新提示", pal.TextMuted, false) {
					a.mu.Lock()
					a.desktopUpdateDismissed = true
					a.mu.Unlock()
					a.invalidate()
				}
			})
		}
		if pending3D && ready3D {
			ui.Row(c.Key("spatial-sync-ready")).
				FillWidth().
				Justify(ui.Center).
				AlignItems(ui.Center).
				Gap(10).
				Padding(7, 16).
				Background(pal.AccentSoft).
				Border(1, pal.Accent.Alpha(0.28)).
				Children(func() {
					ui.Icon(c, iconModel).Size(15, 15).TextColor(pal.Accent)
					ui.Text(c, "PC 3D 转换已就绪，待同步到头显").FontSize(12.5).FontWeight(600).TextColor(pal.TextPrimary)
					if questOn {
						if pillButton(c, "spatial-sync-now-banner", pal, iconSync, "一键同步 PC 3D", true, apkBusy || pushBusy) {
							a.beginPairing("pending-spatial")
						}
						if pillButton(c, "spatial-go-sync", pal, iconQuest, "前往头显页", false, false) {
							a.switchTab(TabSync)
						}
					} else {
						ui.Text(c, "插上 USB 数据线即可一键补同步").FontSize(11.5).TextColor(pal.TextSecondary)
						if pillButton(c, "spatial-go-sync", pal, iconSync, "去同步", true, false) {
							a.switchTab(TabSync)
						}
					}
				})
		}
		if canSuggestMirror {
			message, wake := a.runtimeManager.MirrorHint(c.Now())
			if wake > 0 {
				c.After(wake)
			}
			if message != "" {
				ui.Row(c.Key("mirror-hint")).FillWidth().Justify(ui.Center).AlignItems(ui.Center).Gap(10).Padding(3, 12).Children(func() {
					ui.Text(c, message).FontSize(12).TextColor(pal.StatusWarn)
					if pillButton(c, "mirror-open", pal, iconGear, "去设置", false, false) {
						a.ToggleSettings()
					}
					if iconGhostButton(c, "mirror-dismiss", pal, iconClose, "关闭下载提示", pal.TextMuted, false) {
						a.runtimeManager.DismissMirrorHint()
						a.invalidate()
					}
				})
			}
		}
		if warning != "" {
			ui.Row(c.Key("service-warning")).FillWidth().Justify(ui.Center).Padding(4, 12).Children(func() {
				ui.Text(c, warning).FontSize(12).TextColor(pal.StatusWarn)
			})
		}

		ui.Box(c).FillWidth().Height(1).Background(pal.Divider)

		ui.Column(c.Key("main-viewport")).Grow(1).FillWidth().Padding(20, 28, 20, 28).Children(func() {
			// Dock clicks can change the folder target during this frame.
			a.mu.Lock()
			activeTab := a.tab
			a.mu.Unlock()
			switch activeTab {
			case TabSpatial:
				a.renderModelsPage(c, pal)
			case TabPCFolders:
				a.renderPCFoldersPage(c, pal)
			case TabAvm:
				a.renderAvmPage(c, pal)
			case TabSync:
				a.renderSyncPage(c, pal)
			case TabCache:
				a.renderCachePage(c, pal)
			}
		})
	})

	if settingsOpen {
		a.renderSettingsOverlay(c, pal)
	} else if syncPickerOpen {
		a.renderSyncPickerModal(c, pal)
	} else if showPending3DModal {
		a.renderPendingSpatialModal(c, pal)
	}

	// Bottom-left runtime capsule, only while Python or dependencies install.
	// The guide shows its own progress in place.
	if rt := a.runtimeManager.Status(); rt.Active && !onboarding {
		ui.Column(c.Key("runtime-pill")).
			Absolute().Left(18).Bottom(16).
			Width(280).Padding(9, 13).Gap(6).Radius(14).
			Background(pal.ModalBg).Border(1, pal.PillBorder).
			IgnoreInput(true).
			Children(func() {
				ui.Row(c).FillWidth().AlignItems(ui.Center).Children(func() {
					ui.Text(c, rt.Stage).FontSize(11).TextColor(pal.TextPrimary).SingleLine().Grow(1)
				})
				drawDualLinearBar(c, "runtime-prog", pal, 0, float32(rt.Fraction), true, 3, pal.Accent)
			})
	}

	if notice != "" && noticeLeft > 0 {
		c.After(noticeLeft)
		dotCol := pal.Accent
		switch noticeKind {
		case "ok":
			dotCol = pal.StatusOK
		case "warn":
			dotCol = pal.StatusWarn
		case "err":
			dotCol = pal.StatusErr
		}
		toast := ui.Row(c.Key("toast-pill")).
			Absolute().Right(18).
			Padding(7, 14).Gap(8).Radius(16).
			AlignItems(ui.Center).
			Background(pal.ModalBg).
			Border(1, pal.PillBorder).
			IgnoreInput(true)
		if onboarding {
			toast.Top(48)
		} else {
			toast.Bottom(16)
		}
		toast.Children(func() {
				ui.Box(c).Size(6, 6).Draw(func(p *ui.Painter, r ui.Rect) {
					p.Fill(r, dotCol, 3)
				})
				ui.Text(c, notice).FontSize(11.5).TextColor(pal.TextPrimary).SingleLine()
			})
	}
}

func (a *App) renderPendingSpatialModal(c *ui.Context, pal Palette) {
	a.mu.Lock()
	dev := a.primaryDeviceLocked()
	apkBusy := a.apkBusy
	pushBusy := a.pushBusy
	pushStatus := a.pushStatus
	syncTried := a.pendingSpatialSyncTried
	a.mu.Unlock()

	questOn := dev != nil
	open := true
	ui.DialogBase(c, &open, func(backdrop, panel ui.Element) {
		backdrop.Background(pal.ModalScrim)
		panel.Label("PC 3D 转换已就绪")
		if !pushBusy && panel.Shortcut(0, ui.KeyEscape) {
			open = false
		}
		ui.Column(c.Key("pending-spatial-modal")).
			Width(440).
			Radius(18).
			Padding(20, 22).
			Gap(14).
			Background(pal.ModalBg).
			Border(1, pal.DockBorder).
			Children(func() {
				ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(12).Children(func() {
					ui.Box(c).Size(40, 40).Radius(12).Background(pal.AccentSoft).Center().Children(func() {
						ui.Icon(c, iconModel).Size(20, 20).TextColor(pal.Accent)
					})
					ui.Column(c).Grow(1).Gap(2).Children(func() {
						ui.Text(c, "PC 3D 转换已就绪").FontSize(15).FontWeight(700).TextColor(pal.TextPrimary)
						ui.Text(c, "请将 PC 3D 转换地址同步到头显").FontSize(12).TextColor(pal.TextSecondary)
					})
					if !pushBusy && iconGhostButton(c, "pending-spatial-close", pal, iconClose, "关闭提示", pal.TextMuted, false) {
						open = false
					}
				})

				if questOn {
					ui.Text(c, fmt.Sprintf("电脑端 PC 3D 运行环境与服务已准备完成，已检测到 %s。点击下方按钮即可通过数据线一键补同步；同步完成后即可拔线使用。", dev.DisplayModel())).
						FontSize(12.5).TextColor(pal.TextSecondary)
				} else {
					ui.Text(c, "电脑端 PC 3D 运行环境与服务已准备完成。请用 USB 数据线连接头显并点亮屏幕，连接后即可直接一键同步（关闭此窗后也可随时从顶部高亮条同步）。").
						FontSize(12.5).TextColor(pal.TextSecondary)
				}

				if pushBusy {
					ui.Text(c, "正在同步到头显… 若头显已息屏，请按一下电源键点亮（无需佩戴）。").
						FontSize(11.5).TextColor(pal.Accent)
				} else if syncTried && pushStatus != "" {
					ui.Text(c, pushStatus).FontSize(11.5).TextColor(pal.StatusWarn)
				}

				ui.Row(c).FillWidth().Justify(ui.End).AlignItems(ui.Center).Gap(8).Children(func() {
					if pillButton(c, "pending-spatial-later", pal, nil, "稍后同步", false, pushBusy) {
						open = false
					}
					if questOn {
						if pillButton(c, "pending-spatial-sync-now", pal, iconSync, "一键同步 PC 3D", true, apkBusy || pushBusy) {
							a.mu.Lock()
							a.pendingSpatialSyncTried = true
							a.mu.Unlock()
							a.beginPairing("pending-spatial")
						}
					} else {
						if pillButton(c, "pending-spatial-go-sync", pal, iconQuest, "前往头显页", true, pushBusy) {
							open = false
							a.switchTab(TabSync)
						}
					}
				})
			})
	})
	if !open && !pushBusy {
		a.mu.Lock()
		a.pendingSpatialModal = false
		a.mu.Unlock()
		a.invalidate()
	}
}

func (a *App) renderSyncPickerModal(c *ui.Context, pal Palette) {
	a.mu.Lock()
	pick := a.syncPicker
	dev := a.primaryDeviceLocked()
	apkBusy := a.apkBusy
	pushBusy := a.pushBusy
	avmSt := a.avmSyncStatusLocked()
	spatialSt := a.spatialSyncStatusLocked()
	biliSt := a.biliSyncStatusLocked()
	showExt := a.externalSourceConfiguredLocked()
	extSt := a.externalSyncStatusLocked()
	extName := strings.TrimSpace(a.settings.ExternalSource.Name)
	a.mu.Unlock()

	if !avmSt.ready {
		pick.avm = false
	}
	if !spatialSt.ready {
		pick.spatial = false
	}
	if !biliSt.ready {
		pick.bilibili = false
	}
	if !showExt || !extSt.ready {
		pick.external = false
	}
	questOn := dev != nil

	open := true
	ui.DialogBase(c, &open, func(backdrop, panel ui.Element) {
		backdrop.Background(pal.ModalScrim)
		panel.Label("选择要同步的项目")
		if panel.Shortcut(0, ui.KeyEscape) {
			open = false
		}
		ui.Column(c.Key("sync-picker-modal")).
			Width(476).
			Radius(18).
			Padding(20, 22).
			Gap(14).
			Background(pal.ModalBg).
			Border(1, pal.DockBorder).
			Children(func() {
				ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(12).Children(func() {
					ui.Box(c).Size(40, 40).Radius(12).Background(pal.AccentSoft).Center().Children(func() {
						ui.Icon(c, iconSync).Size(19, 19).TextColor(pal.Accent)
					})
					ui.Column(c).Grow(1).Gap(2).Children(func() {
						ui.Text(c, "选择要同步的项目").FontSize(15).FontWeight(700).TextColor(pal.TextPrimary)
						ui.Text(c, "仅覆盖勾选的项目，未勾选项保留头显原有配置").FontSize(12).TextColor(pal.TextSecondary)
					})
					if iconGhostButton(c, "sync-picker-close", pal, iconClose, "关闭", pal.TextMuted, false) {
						open = false
					}
				})

				renderPickRow := func(key, title string, checked *bool, st syncItemStatus, onToggle func(bool)) {
					bg := pal.Card
					bdr := pal.CardBorder
					if *checked && st.ready {
						bg = pal.AccentSoft.Alpha(0.55)
						bdr = pal.Accent.Alpha(0.35)
					}
					badgeBg := pal.SubtleBg
					badgeCol := pal.TextMuted
					if st.ready {
						badgeBg = pal.StatusOKBg
						badgeCol = pal.StatusOK
					} else if st.warn {
						badgeBg = pal.StatusWarnBg
						badgeCol = pal.StatusWarn
					}
					detailCol := pal.TextSecondary
					if !st.ready {
						detailCol = pal.TextMuted
						if st.warn {
							detailCol = pal.StatusWarn
						}
					}
					ui.Column(c.Key(key+"-card")).
						FillWidth().
						Padding(11, 14).
						Gap(5).
						Radius(11).
						Background(bg).
						Border(1, bdr).
						Children(func() {
							ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(8).Children(func() {
								v := *checked
								if ui.Checkbox(c.Key(key), &v, title).Disabled(!st.ready).Changed() {
									*checked = v
									onToggle(v)
								}
								ui.Spacer(c)
								ui.Box(c).Padding(2, 8).Radius(6).Background(badgeBg).Children(func() {
									ui.Text(c, st.badge).FontSize(11).FontWeight(600).TextColor(badgeCol).SingleLine()
								})
							})
							ui.Text(c, st.detail).FontSize(11.5).TextColor(detailCol).SingleLine().Tooltip(st.detail)
						})
				}

				ui.Column(c).FillWidth().Gap(8).Children(func() {
					renderPickRow("sync-pick-avm", "电脑共享与连接", &pick.avm, avmSt, func(v bool) {
						a.mu.Lock()
						a.syncPicker.avm = v
						a.mu.Unlock()
					})
					renderPickRow("sync-pick-spatial", "PC 3D 转换", &pick.spatial, spatialSt, func(v bool) {
						a.mu.Lock()
						a.syncPicker.spatial = v
						a.mu.Unlock()
					})
					renderPickRow("sync-pick-bili", "B 站账号", &pick.bilibili, biliSt, func(v bool) {
						a.mu.Lock()
						a.syncPicker.bilibili = v
						a.mu.Unlock()
					})
					if showExt {
						extTitle := "第三方源"
						if extName != "" {
							extTitle = "第三方源（" + extName + "）"
						}
						renderPickRow("sync-pick-ext", extTitle, &pick.external, extSt, func(v bool) {
							a.mu.Lock()
							a.syncPicker.external = v
							a.mu.Unlock()
						})
					}
				})

				sel := syncSelection{avm: pick.avm, spatial: pick.spatial, bilibili: pick.bilibili, external: pick.external}
				selectedCount := sel.count()
				if !questOn {
					ui.Text(c, "头显数据线已断开，请重新插线后再确认同步").FontSize(11.5).TextColor(pal.StatusWarn)
				} else if selectedCount == 0 {
					ui.Text(c, "请至少勾选 1 个已就绪的项目").FontSize(11.5).TextColor(pal.TextMuted)
				}

				ui.Row(c).FillWidth().Justify(ui.End).AlignItems(ui.Center).Gap(8).Children(func() {
					if pillButton(c, "sync-picker-cancel", pal, nil, "取消", false, false) {
						open = false
					}
					confirmLbl := "覆盖同步"
					if selectedCount > 0 {
						confirmLbl = fmt.Sprintf("覆盖同步（%d 项）", selectedCount)
					}
					if pillButton(c, "sync-picker-confirm", pal, iconSync, confirmLbl, true, !questOn || selectedCount == 0 || apkBusy || pushBusy) {
						open = false
						a.confirmSyncPicker(syncSelection{avm: pick.avm, spatial: pick.spatial, bilibili: pick.bilibili, external: pick.external})
					}
				})
			})
	})
	if !open {
		a.closeSyncPicker()
	}
}
