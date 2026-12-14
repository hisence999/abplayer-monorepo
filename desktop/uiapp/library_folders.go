package uiapp

import (
	"context"
	"errors"
	"fmt"
	"path/filepath"
	"slices"
	"strings"

	"github.com/egoist/mygo"
	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/avm"
	"ab-player-desktop/internal/service"
)

// Video shares and photo shares are managed independently on PC 文件夹 and during onboarding.
// AVM 片匣 scan roots and scraping are managed exclusively in AVM 片匣 Web.
type libraryFoldersState struct {
	shares, photos folderState
}

func (a *App) currentFoldersLocked() *folderState {
	return &a.folders.shares
}

type folderChange struct {
	add    []string
	remove string
}

type folderState struct {
	target          avm.FolderTarget
	list            avm.LibraryFolders
	loading, saving bool
	err             string
	retry           *folderChange
}

func (a *App) folderTargetLocked() avm.FolderTarget {
	target, _ := a.folderListLocked(false)
	return target
}

// Once a save starts, validate the original target even if the user has
// navigated to another page. Never redirect the write to the visible list.
func (a *App) folderServiceTargetLocked() avm.FolderTarget {
	if a.settings.Staging() || !a.avmOnline || !matchesLibrary(a.settings, a.avmHealth) || a.avmManager.Ownership() == service.None {
		return avm.FolderTarget{}
	}
	return avm.FolderTarget{ID: a.avmHealth.LibraryID, Port: a.settings.AvmPort}
}

func (a *App) refreshLibraryFolders(force bool) {
	a.refreshFolderList(force, false)
	a.refreshFolderList(force, true)
}

func (a *App) folderListLocked(photos bool) (avm.FolderTarget, *folderState) {
	target := a.folderServiceTargetLocked()
	target.Photos = photos
	if a.onboardingActiveLocked() {
		if a.onboard.step != obLibrary || a.onboard.skipLibrary {
			target.ID = ""
		}
	} else if a.tab != TabPCFolders {
		target.ID = ""
	}
	if photos {
		return target, &a.folders.photos
	}
	return target, &a.folders.shares
}

func (a *App) sameFolderServiceLocked(target avm.FolderTarget) bool {
	if target.Library {
		return false
	}
	current := a.folderServiceTargetLocked()
	current.Photos = target.Photos
	return current == target
}

func (a *App) refreshFolderList(force, photos bool) {
	a.mu.Lock()
	serviceTarget := a.folderServiceTargetLocked()
	if serviceTarget.ID == "" {
		a.folders.shares.list = avm.LibraryFolders{}
		a.folders.photos.list = avm.LibraryFolders{}
	}
	target, f := a.folderListLocked(photos)
	load := target.ID != "" && (force || f.target != target || (f.err == "" && f.list.Paths == nil))
	a.mu.Unlock()
	if load {
		a.requestFolders(target, nil)
	}
}

func sameFolder(a, b string) bool {
	return strings.EqualFold(filepath.Clean(a), filepath.Clean(b))
}

// Keep previous byte-for-byte intact for the server's stale-write check.
// Reapply only the user's edit on retry, never replace with a stale local list.
func (c folderChange) apply(list avm.LibraryFolders) *avm.FolderUpdate {
	paths := make([]string, 0, len(list.Paths)+len(c.add))
	for _, p := range list.Paths {
		if c.remove == "" || !sameFolder(p, c.remove) {
			paths = append(paths, p)
		}
	}
	for _, p := range c.add {
		if p != "" && !slices.ContainsFunc(paths, func(old string) bool { return sameFolder(old, p) }) {
			paths = append(paths, filepath.Clean(p))
		}
	}
	if slices.Equal(paths, list.Paths) {
		return nil
	}
	return &avm.FolderUpdate{LibraryID: list.LibraryID, Previous: list.Paths, Paths: paths}
}

func (a *App) requestFolders(target avm.FolderTarget, edit *folderChange) {
	a.mu.Lock()
	current, f := a.folderListLocked(target.Photos)
	if target.ID == "" || target.Library || target != current || f.loading || f.saving {
		a.mu.Unlock()
		if edit != nil {
			a.setNotice("warn", "文件夹未保存，请等待当前服务就绪后重试")
		}
		return
	}
	if f.target != target {
		*f = folderState{target: target}
	}
	f.loading, f.saving = edit == nil, edit != nil
	a.mu.Unlock()
	a.invalidate()
	go func() {
		list, err := a.loadOrEditFolders(target, edit)
		a.mu.Lock()
		f.loading, f.saving = false, false
		if a.sameFolderServiceLocked(target) {
			if list.Paths != nil {
				f.list = list
			}
			if err != nil {
				f.err, f.retry = err.Error(), edit
			} else {
				f.err, f.retry = "", nil
			}
		}
		a.mu.Unlock()
		a.invalidate()
	}()
}

func (a *App) loadOrEditFolders(target avm.FolderTarget, edit *folderChange) (avm.LibraryFolders, error) {
	ctx := context.Background()
	list, err := a.avmManager.Folders(ctx, target, nil)
	if err != nil || edit == nil {
		return list, err
	}
	change := edit.apply(list)
	if change == nil {
		if len(edit.add) > 0 {
			a.setNotice("info", "所选文件夹已在列表中")
		}
		return list, nil
	}
	a.mu.Lock()
	valid := a.sameFolderServiceLocked(target)
	a.mu.Unlock()
	select {
	case <-a.stopCh:
		return list, context.Canceled
	default:
	}
	if !valid {
		return list, errors.New("服务已切换，请重新选择文件夹")
	}
	result, err := a.avmManager.Folders(ctx, target, change)
	if err != nil {
		return list, err
	}
	return result, nil
}

func (a *App) pickLibraryFolders(target avm.FolderTarget) {
	a.mu.Lock()
	win := a.win
	a.mu.Unlock()
	go func() {
		title := "选择视频文件夹（可多选）"
		if target.Photos {
			title = "选择图片文件夹（可多选）"
		}
		paths, err := a.openDialog(mygo.OpenDialogOptions{
			Parent: win, Title: title, Directory: true, Multiple: true,
		})
		if err != nil {
			a.setNotice("err", "选择文件夹失败："+err.Error())
		} else if len(paths) > 0 {
			a.requestFolders(target, &folderChange{add: paths})
		}
	}()
}

func (a *App) renderLibraryFolders(c *ui.Context, pal Palette) {
	a.renderFolderList(c, pal, false)
}

func folderCardCopy(path string, photos bool) (title, sub string) {
	clean := filepath.Clean(path)
	if len([]rune(clean)) <= 32 {
		if photos {
			return clean, "图片目录 · 含子目录 · JPG / PNG / WebP / BMP"
		}
		return clean, "视频目录 · 含子目录 · 按原目录直连播放"
	}
	base := filepath.Base(clean)
	if base == "" || base == "." || base == string(filepath.Separator) {
		base = clean
	}
	return base, clean
}

func (a *App) renderFolderList(c *ui.Context, pal Palette, photos bool) {
	a.mu.Lock()
	target, state := a.folderListLocked(photos)
	f := *state
	staging := a.settings.Staging()
	onboarding := a.onboardingActiveLocked()
	a.mu.Unlock()
	if target != f.target {
		f = folderState{}
	}
	list := f.list
	disabled := target.ID == "" || f.loading || f.saving || list.Paths == nil
	key := "video-folders"
	folderSVG := svgFolderVideo
	if photos {
		key = "photo-folders"
		folderSVG = svgFolderPhoto
	}

	title := "视频文件夹"
	add := "添加视频文件夹"
	subDesc := "共享本地视频目录，头显按原目录浏览播放；可与 AVM 片匣目录重叠，取消共享保留原文件。"
	if photos {
		title = "图片文件夹"
		add = "添加图片文件夹"
		subDesc = "仅共享 JPG、PNG、WebP 和 BMP 图片，头显在「PC 文件夹 → 图片」中查看；取消共享保留原图。"
	}
	hint, col := subDesc, pal.TextSecondary
	waitMsg := ""
	switch {
	case staging:
		hint = "隔离验收期间无法更改文件夹"
	case target.ID == "":
		waitMsg = "请先启动并核验电脑共享服务"
	case f.saving:
		hint = "正在保存文件夹…"
	case f.err != "":
		hint, col = f.err, pal.StatusErr
	case list.Paths == nil:
		waitMsg = "正在读取文件夹…"
	}

	ui.Column(c.Key(key)).FillWidth().Gap(10).Children(func() {
		ui.Row(c).FillWidth().Gap(10).AlignItems(ui.Center).Children(func() {
			ui.Column(c).Grow(1).Gap(2).Children(func() {
				ui.Row(c).AlignItems(ui.Center).Gap(8).Children(func() {
					ui.Text(c, title).FontSize(14.5).FontWeight(600).TextColor(pal.TextPrimary)
					if list.Paths != nil {
						ui.Box(c).Padding(1, 7).Radius(6).Background(pal.SubtleBg).Border(1, pal.CardBorder).Children(func() {
							ui.Text(c, fmt.Sprintf("%d", len(list.Paths))).FontSize(11).FontWeight(600).TextColor(pal.TextSecondary)
						})
					}
				})
				ui.Text(c, hint).FontSize(12).TextColor(col).SingleLine().Tooltip(hint)
			})
			if f.err != "" && pillButton(c, key+"-retry", pal, iconRefresh, "重试", false, f.loading || f.saving) {
				a.requestFolders(target, f.retry)
			}
			if !staging {
				if pillButton(c, key+"-add", pal, iconPlus, add, true, disabled) {
					a.pickLibraryFolders(target)
				}
			}
		})

		if target.ID == "" || list.Paths == nil {
			if waitMsg == "" {
				waitMsg = hint
			}
			surfaceCard(c.Key(key+"-wait"), pal, 12, 14, 18).FillWidth().Children(func() {
				ui.Row(c).FillWidth().Gap(12).AlignItems(ui.Center).Children(func() {
					ui.Box(c).Size(32, 28).Center().Children(func() {
						ui.Icon(c, iconFolder).Size(20, 20).TextColor(pal.TextMuted)
					})
					ui.Text(c, waitMsg).Grow(1).FontSize(12.5).TextColor(pal.TextSecondary).SingleLine().Tooltip(waitMsg)
				})
			})
			return
		}
		if len(list.Paths) == 0 {
			emptyText := "暂未添加视频文件夹 · 点击右上角「添加视频文件夹」随时共享"
			if photos {
				emptyText = "暂未添加图片文件夹 · 点击右上角「添加图片文件夹」随时共享"
			}
			if onboarding {
				if photos {
					emptyText = "暂未添加图片文件夹 · 可留空直接继续，后续在「PC 文件夹」页随时添加"
				} else {
					emptyText = "暂未添加视频文件夹 · 可留空直接继续，后续在「PC 文件夹」页随时添加"
				}
			}
			surfaceCard(c.Key(key+"-empty"), pal, 12, 15, 18).FillWidth().Children(func() {
				ui.Row(c).FillWidth().Gap(12).AlignItems(ui.Center).Children(func() {
					ui.Box(c).Size(32, 28).Center().Children(func() {
						ui.Icon(c, iconFolder).Size(20, 20).TextColor(pal.TextMuted)
					})
					ui.Text(c, emptyText).Grow(1).FontSize(12.5).TextColor(pal.TextMuted).SingleLine().Tooltip(emptyText)
				})
			})
			return
		}
		for i, path := range list.Paths {
			itemKey := fmt.Sprintf("%s-item-%d", key, i)
			name, sub := folderCardCopy(path, photos)
			row := ui.Row(c.Key(itemKey)).
				FillWidth().
				Padding(13, 18).
				Gap(14).
				Radius(12).
				AlignItems(ui.Center).
				Background(pal.Card).
				Border(1, pal.CardBorder)
			hov := clamp01(row.AnimateTo("hov", boolFloat(row.Hovered()), hoverEase))
			row.Draw(func(p *ui.Painter, r ui.Rect) {
				if hov > 0.01 {
					p.Fill(r, pal.HoverFill.Alpha(0.05*hov), 12)
				}
			})
			row.Children(func() {
				ui.Image(c, folderSVG).Size(32, 28)
				ui.Column(c).Grow(1).Gap(2).Children(func() {
					ui.Text(c, name).FontSize(14).FontWeight(600).TextColor(pal.TextPrimary).SingleLine().Tooltip(path)
					ui.Text(c, sub).FontSize(12).TextColor(pal.TextSecondary).SingleLine().Tooltip(path)
				})
				ui.Text(c, "已共享").FontSize(12.5).FontWeight(600).TextColor(pal.StatusOK).SingleLine()
				if sizedPillButton(c, itemKey+"-remove", pal, nil, "取消共享", false, disabled, 28, 11, 12) {
					a.requestFolders(target, &folderChange{remove: path})
				}
			})
		}
	})
}

// Do not run the ordinary Stop action here. It can offer to stop external
// processes. Only the child launched by this instance may be stopped.
func (a *App) stopSkippedLibrary() {
	a.mu.Lock()
	action := &a.power[TabAvm]
	if !a.settings.LibraryDisabled || !a.onboard.skipLibrary || a.settings.Staging() ||
		!a.avmManager.ManagedRunning() || action.pending != "" || a.spatialOnline ||
		a.spatialManager.Ownership() != service.None || a.power[TabSpatial].pending != "" ||
		a.folders.shares.saving || a.folders.photos.saving {
		a.mu.Unlock()
		return
	}
	action.pending = "停止中"
	a.mu.Unlock()
	go func() {
		err := a.avmManager.Stop()
		a.mu.Lock()
		action.pending = ""
		if err == nil {
			action.launched = false
		} else {
			action.failure = err.Error()
		}
		a.mu.Unlock()
		a.invalidate()
	}()
}
