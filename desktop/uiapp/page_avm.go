package uiapp

import (
	"fmt"
	"path/filepath"

	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/service"
)

func (a *App) renderPCFoldersPage(c *ui.Context, pal Palette) {
	a.mu.Lock()
	port := a.settings.AvmPort
	power := a.powerLocked(TabAvm)
	trusted := a.avmOnline && matchesLibrary(a.settings, a.avmHealth)
	foldersLoading := a.folders.shares.loading || a.folders.photos.loading
	a.mu.Unlock()

	ui.Column(c.Key("page-pc-folders")).Fill().Gap(18).Children(func() {
		renderPageHeader(c, pal, "pc-folders-head", "PC 文件夹", "选择一个或多个本地文件夹，在头显中按原目录直接浏览和播放", func() {
			ui.Row(c.Key("pc-status")).
				AlignItems(ui.Center).
				Gap(8).
				Padding(5, 8, 5, 12).
				Radius(10).
				Background(pal.Card).
				Border(1, pal.CardBorder).
				Children(func() {
					statusDot(c, pal, trusted, power.locked)
					svcText := "电脑共享服务 · " + power.stage
					if trusted {
						svcText = fmt.Sprintf("电脑共享服务 · 运行中 :%d", port)
					}
					ui.Text(c, svcText).FontSize(12).FontWeight(500).TextColor(pal.TextSecondary).SingleLine().Tooltip(svcText)
					if trusted && spinIconGhostButton(c, "folders-refresh", pal, iconRefresh, "刷新文件夹", pal.Accent, foldersLoading, foldersLoading) {
						a.refreshLibraryFolders(true)
					}
					if sizedPillButton(c, "pc-power", pal, iconPower, power.button, !power.running, power.locked, 28, 11, 12) {
						a.toggleService(TabAvm, power)
					}
				})
		})
		if power.detail != "" && !trusted {
			ui.Row(c.Key("pc-power-detail")).
				FillWidth().
				AlignItems(ui.Center).
				Gap(8).
				Padding(9, 14).
				Radius(10).
				Background(pal.StatusWarnBg).
				Border(1, pal.StatusWarnBdr).
				Children(func() {
					ui.Text(c, power.detail).Grow(1).FontSize(12).TextColor(pal.StatusWarn).SingleLine().Tooltip(power.detail)
				})
		}
		ui.Scroll(c.Key("pc-folders")).Grow(1).FillWidth().Scrollbars(false).Children(func() {
			ui.Column(c).FillWidth().Gap(22).Padding(0, 0, 12, 0).Children(func() {
				a.renderFolderList(c, pal, false)
				a.renderFolderList(c, pal, true)
			})
		})
	})
}

func (a *App) renderAvmPage(c *ui.Context, pal Palette) {
	a.mu.Lock()
	a.invalidateChangedPairingLocked()
	online := a.avmOnline
	branch := a.avmBranch
	health := a.avmHealth
	info := a.avmInfo
	port := a.settings.AvmPort
	staging := a.settings.Staging()
	avmEnabled := a.settings.AvmEnabled
	ageConfirmed := a.avmAgeConfirmed || avmEnabled
	rebuildWeb := a.rebuildWebUI
	showLogs := a.showAvmLogs
	revealTok := a.revealToken
	advanced := a.avmAdvanced
	db := a.settings.AvmDbPath
	power := a.powerLocked(TabAvm)
	movies := a.avmMovies
	trusted := online && matchesLibrary(a.settings, health)
	dev := a.primaryDeviceLocked()
	apkBusy := a.apkBusy
	pushBusy := a.pushBusy
	pushDone := a.pushDone
	pushStatus := a.pushStatus
	ack := a.lastAck
	warnMsg := a.serviceWarningLocked()
	a.mu.Unlock()

	questOn := dev != nil
	pack := a.avmManager.PackState()

	ui.Scroll(c.Key("avm-options")).Fill().Scrollbars(false).Children(func() {
		ui.Column(c.Key("page-avm")).FillWidth().Gap(14).Padding(0, 0, 20, 0).Children(func() {
			renderPageHeader(c, pal, "avm-head", "AVM 片匣", "面向成年用户的本地影片管理与自动刮削，与 PC 文件夹相互独立", nil)

			// Card 1: AVM 片匣 Runtime Status, Power & Web Shortcut
			surfaceCard(c.Key("avm-status-card"), pal, 12, 16, 18).FillWidth().Gap(12).Children(func() {
				ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(14).Children(func() {
					ui.Box(c).Size(42, 42).Radius(11).Background(pal.StatusErr.Alpha(0.11)).Center().Children(func() {
						ui.Icon(c, iconAvm).Size(22, 22).TextColor(pal.StatusErr)
					})

					ui.Column(c).Grow(1).Gap(4).Children(func() {
						ui.Row(c).AlignItems(ui.Center).Gap(8).Children(func() {
							ui.Text(c, "AVM 片匣").FontSize(14.5).FontWeight(600).TextColor(pal.TextPrimary)
							ui.Box(c).Padding(2, 7, 2, 7).Radius(6).Background(pal.StatusErr.Alpha(0.12)).Children(func() {
								ui.Text(c, "R18 成人影片").FontSize(11).FontWeight(600).TextColor(pal.StatusErr)
							})
							ui.Text(c, power.stage).FontSize(12).TextColor(pal.TextSecondary)
							owner := "未托管"
							if power.owner == service.Managed {
								owner = "桌面托管"
							} else if power.owner == service.External {
								owner = "外部服务"
							}
							ui.Text(c, owner).FontSize(12).TextColor(pal.Accent)
							if health.Version != "" {
								ui.Text(c, "v"+health.Version).FontSize(11.5).TextColor(pal.TextMuted)
							}
						})
						sub := fmt.Sprintf(":%d", port)
						subCol := pal.TextSecondary
						if online {
							tokDisp := "令牌未获取"
							if info.AccessToken != "" && revealTok {
								tokDisp = "令牌 " + info.AccessToken
							} else if info.AccessToken != "" {
								tokDisp = "已获取令牌"
							}
							sub = fmt.Sprintf(":%d 在线 · %s", port, tokDisp)
						}
						if power.detail != "" {
							sub, subCol = power.detail, pal.StatusErr
						}
						ui.Text(c, sub).FontSize(12).TextColor(subCol).SingleLine().Tooltip(sub)
					})

					ui.Row(c).Gap(8).AlignItems(ui.Center).Children(func() {
						if online && info.AccessToken != "" {
							tokTip := "显示访问令牌"
							if revealTok {
								tokTip = "隐藏访问令牌"
							}
							if iconGhostButton(c, "avm-reveal-tok", pal, iconShield, tokTip, pal.Accent, revealTok) {
								a.mu.Lock()
								a.revealToken = !a.revealToken
								a.mu.Unlock()
								a.invalidate()
							}
						}
						if sizedPillButton(c, "avm-open-web", pal, iconExternal, "打开 AVM 片匣 Web", true, !online, 36, 16, 13) {
							a.openAvmWeb()
						}
						if pillButton(c, "avm-power", pal, iconPower, power.button, !power.running, power.locked) {
							a.toggleService(TabAvm, power)
						}
					})
				})
				ui.Box(c).FillWidth().Height(1).Background(pal.Divider)
				label, identity := "配置路径", "待核验"
				color := pal.TextSecondary
				if online {
					label, db = "当前路径", health.DBPath
					identity, color = "核验失败 · "+health.LibraryID, pal.StatusWarn
					if trusted {
						identity, color = "已核验 · "+health.LibraryID, pal.StatusOK
					}
				}
				ui.Text(c, label+"    "+db).FontSize(12).TextColor(pal.TextPrimary).SingleLine().Tooltip(db)
				ui.Row(c).FillWidth().Gap(10).AlignItems(ui.Center).Children(func() {
					ui.Text(c, "library_id    "+identity).Grow(1).FontSize(12).TextColor(color).SingleLine().Tooltip(identity)
					count := "影片数待获取"
					if trusted && movies != nil {
						count = fmt.Sprintf("%d 部影片", *movies)
					}
					ui.Text(c, count).FontSize(13.5).FontWeight(600).TextColor(pal.TextPrimary)
					if trusted && iconGhostButton(c, "refresh-count", pal, iconRefresh, "刷新影片数", pal.Accent, false) {
						go a.refreshMovieCount()
					}
				})
				if warnMsg != "" {
					ui.Text(c, warnMsg).FontSize(12).TextColor(pal.StatusWarn).SingleLine().Tooltip(warnMsg)
				}
			})

			// Card 2: Headset Authorization / Sync Status & Web Folder Entry
			surfaceCard(c.Key("avm-sync-card"), pal, 12, 16, 18).FillWidth().Gap(12).Children(func() {
				syncVerified := pushDone && ack.Results.Avm.Verified
				ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(10).Children(func() {
					statusDot(c, pal, avmEnabled && syncVerified, pushBusy)
					title := "头显端未开启 AVM 片匣"
					detail := "当前头显不显示 AVM 片匣入口，不影响 PC 文件夹与 PC 3D 转换；可开启并同步，或直接同步关闭状态。"
					detailCol := pal.TextSecondary
					if !avmEnabled {
						switch {
						case pushBusy:
							title = "正在同步到头显"
							detail = pushStatus
						case syncVerified:
							title = "头显已同步关闭 AVM 片匣"
							detail = "头显端不显示 AVM 片匣入口，PC 文件夹与 PC 3D 转换仍正常可用。"
						case !pushDone && pushStatus != "":
							title = "头显同步未完成"
							detail, detailCol = pushStatus, pal.StatusWarn
						}
					} else {
						switch {
						case pushBusy:
							title = "正在同步 AVM 片匣到头显"
							detail = pushStatus
						case syncVerified:
							title = "头显已授权并同步 AVM 片匣"
							detail = "头显已保存访问地址与共享令牌，拔下数据线即可通过局域网访问。"
						case !pushDone && pushStatus != "":
							title = "头显同步未完成"
							detail, detailCol = pushStatus, pal.StatusWarn
						case questOn:
							title = "已开启 AVM 片匣 · 已连接 " + dev.DisplayModel()
							detail = "点击下方按钮将访问地址、共享令牌与开启状态同步到头显。"
						default:
							title = "已开启 AVM 片匣 · 待同步到头显"
							detail = "请通过 USB 数据线连接头显后同步（与 PC 文件夹共用同一令牌）。"
						}
					}
					ui.Column(c).Grow(1).Gap(3).Children(func() {
						ui.Text(c, title).FontSize(14).FontWeight(600).TextColor(pal.TextPrimary)
						ui.Text(c, detail).FontSize(12).TextColor(detailCol).SingleLine().Tooltip(detail)
					})
					if !staging {
						ae := avmEnabled
						switchDisabled := apkBusy || pushBusy || (!avmEnabled && !ageConfirmed)
						if ui.Switch(c.Key("avm-enabled-switch"), &ae).Label("头显显示 AVM 片匣").Disabled(switchDisabled).Changed() {
							a.mu.Lock()
							if ae && !a.avmAgeConfirmed && !a.settings.AvmEnabled {
								a.mu.Unlock()
								return
							}
							a.settings.AvmEnabled = ae
							if ae {
								a.avmAgeConfirmed = true
								a.settings.LibraryDisabled = false
								a.settings.PushAvm = true
							}
							a.saveAsyncLocked()
							a.mu.Unlock()
							a.invalidate()
						}
						ui.Text(c, "头显显示").FontSize(12).TextColor(pal.TextSecondary)
					}
				})
				if !staging && !avmEnabled {
					ac := ageConfirmed
					if ui.Checkbox(c.Key("avm-page-age-box"), &ac, "我已满 18 周岁，确认开启成人影片管理功能（AVM 片匣）").Disabled(apkBusy || pushBusy).Changed() {
						a.mu.Lock()
						a.avmAgeConfirmed = ac
						a.mu.Unlock()
						a.invalidate()
					}
				}
				if !staging {
					ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(8).Children(func() {
						if !avmEnabled {
							if pillButton(c, "avm-enable-sync", pal, iconSync, "开启并同步到头显", true, apkBusy || pushBusy || !ageConfirmed) {
								a.EnableAndSyncAvm()
							}
							if questOn {
								if pillButton(c, "avm-sync-off", pal, iconSync, "同步关闭状态", false, apkBusy || pushBusy || !trusted) {
									a.SyncAvmToQuest()
								}
							}
						} else if questOn {
							if pillButton(c, "avm-sync-now", pal, iconSync, "同步到头显", !syncVerified, apkBusy || pushBusy || !trusted) {
								a.SyncAvmToQuest()
							}
						} else {
							if pillButton(c, "avm-go-sync", pal, iconQuest, "前往头显页", false, false) {
								a.switchTab(TabSync)
							}
						}
						ui.Spacer(c)
						if pillButton(c, "avm-web-folders", pal, iconExternal, "设置 AVM 文件夹位置", false, !online) {
							a.openAvmWebSettings()
						}
					})
				}
				ui.Box(c).FillWidth().Height(1).Background(pal.Divider)
				ui.Text(c, "扫描目录、最小体积与自动刮削均在 AVM 片匣 Web 端配置。").FontSize(12).TextColor(pal.TextMuted).SingleLine()
			})

			if advancedToggle(c, pal, "avm-advanced", advanced) {
				a.mu.Lock()
				a.avmAdvanced = !a.avmAdvanced
				a.mu.Unlock()
				a.invalidate()
			}
			if advanced {
				if branch != "" {
					ui.Text(c, "Git 分支 · "+branch).FontSize(12).TextColor(pal.TextMuted)
				}
				// Standalone AVM Executable Packaging
				surfaceCard(c.Key("avm-pack-card"), pal, 12, 16, 18).FillWidth().Gap(12).Children(func() {
					ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(12).Children(func() {
						shieldCol := pal.TextMuted
						if pack.CleanVerified {
							shieldCol = pal.StatusOK
						} else if pack.Running {
							shieldCol = pal.Accent
						} else if pack.Error != "" {
							shieldCol = pal.StatusErr
						}
						drawProgressRing(c, "avm-pack-ring", pal, 48, 3.5, float32(pack.Progress), shieldCol, pack.Running, func() {
							if pack.Running {
								ui.Text(c, fmt.Sprintf("%.0f%%", pack.Progress*100)).FontSize(10).FontWeight(600).TextColor(pal.TextPrimary)
							} else {
								ui.Icon(c, iconModel).Size(18, 18).TextColor(shieldCol)
							}
						})

						ui.Column(c).Grow(1).Gap(3).Children(func() {
							ui.Text(c, "打包独立程序").FontSize(14).FontWeight(600).TextColor(pal.TextPrimary)
							stage := "构建免安装单文件 AVM.exe（缺少 PyInstaller 时自动补齐）"
							if pack.Running {
								stage = pack.Stage
							} else if pack.Error != "" {
								stage = pack.Error
							} else if pack.OutputEXE != "" {
								stage = fmt.Sprintf("已生成 %s · %s", filepath.Base(pack.OutputEXE), humanBytes(pack.SizeBytes))
							}
							stCol := pal.TextSecondary
							if pack.Error != "" {
								stCol = pal.StatusErr
							} else if pack.CleanVerified {
								stCol = pal.StatusOK
							}
							ui.Text(c, stage).FontSize(12).TextColor(stCol).SingleLine().Tooltip(stage)
						})

						ui.Row(c).Gap(8).AlignItems(ui.Center).Children(func() {
							if pack.CleanDir != "" && !pack.Running {
								if iconGhostButton(c, "avm-open-clean", pal, iconFolder, "打开输出目录", pal.Accent, false) {
									_ = mygo.Shell.OpenPath(pack.CleanDir)
								}
							}
							if pack.Running {
								if pillButton(c, "avm-pack-cancel", pal, iconStop, "中止", false, false) {
									a.avmManager.CancelPack()
								}
							} else {
								if pillButton(c, "avm-pack-start", pal, iconApk, "开始打包", true, false) {
									a.StartCleanAvmPack()
								}
							}
						})
					})

					if pack.Running || pack.Progress > 0 {
						barCol := pal.Accent
						if pack.CleanVerified {
							barCol = pal.StatusOK
						} else if pack.Error != "" {
							barCol = pal.StatusErr
						}
						drawDualLinearBar(c, "avm-pack-bar", pal, 0, float32(pack.Progress), pack.Running, 4, barCol)
					}

					// Minimal option row
					ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(12).Children(func() {
						reb := rebuildWeb
						if ui.Switch(c.Key("avm-rebuild-web"), &reb).Changed() {
							a.mu.Lock()
							a.rebuildWebUI = reb
							a.mu.Unlock()
							a.invalidate()
						}
						ui.Text(c, "同步重编 web_src 前端").FontSize(12).TextColor(pal.TextMuted)
						ui.Spacer(c)
						if pack.SHA256 != "" {
							ui.Text(c, "SHA256 "+pack.SHA256[:12]+"…").FontSize(11.5).TextColor(pal.TextMuted)
						}
					})
				})
			}

			// Collapsible live output console
			ui.Row(c).FillWidth().AlignItems(ui.Center).Children(func() {
				btn := ui.ButtonBase(c.Key("avm-logs-toggle")).Cursor(ui.CursorPointer).Children(func() {
					lbl := "展开后端与构建日志"
					if showLogs {
						lbl = "收起日志"
					}
					ui.Text(c, lbl).FontSize(12).TextColor(pal.TextMuted)
				})
				if btn.Clicked() {
					a.mu.Lock()
					a.showAvmLogs = !a.showAvmLogs
					a.mu.Unlock()
					a.invalidate()
				}
			})

			if showLogs {
				combined := a.avmManager.PackLogs()
				if len(combined) == 0 {
					combined = a.avmManager.Logs()
				}
				renderLogBox(c, "avm-log-box", pal, combined)
			}
		})
	})
}
