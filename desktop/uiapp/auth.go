package uiapp

import (
	"context"
	"time"

	"ab-player-desktop/internal/syncpush"
)

// Only explicitly requested operations may send credentials to Spatial.
// Serialize import/logout so that a late login cannot restore a cleared cookie.
func (a *App) storeBili(gen uint64, s syncpush.BiliSession) {
	a.authMu.Lock()
	defer a.authMu.Unlock()
	a.mu.Lock()
	if gen != a.authGen {
		a.mu.Unlock()
		return
	}
	if err := syncpush.SaveSession(s); err != nil {
		a.mu.Unlock()
		a.setNotice("err", "无法加密保存 B 站凭据")
		return
	}
	a.biliSession = s
	if a.onboardingActiveLocked() {
		a.onboard.syncBili = true
	}
	a.qrModalOpen = false
	a.qrStatus = ""
	a.mu.Unlock()
	a.setNotice("ok", "B 站已登录 · "+s.Username)
}

func (a *App) SyncBiliToSpatial() {
	go func() {
		a.authMu.Lock()
		defer a.authMu.Unlock()
		a.refreshBindings(context.Background(), false)
		client := a.writableSpatial()
		if client == nil {
			return
		}
		a.mu.Lock()
		cookies := syncpush.ToNetscapeTxt(a.biliSession.Cookies)
		ready := a.biliSession.LoggedIn && len(a.biliSession.Cookies) > 0
		a.mu.Unlock()
		if !ready {
			a.setNotice("warn", "请先登录 B 站")
			return
		}
		ctx, cancel := context.WithTimeout(context.Background(), 12*time.Second)
		defer cancel()
		if err := client.SyncBilibiliCookies(ctx, cookies); err != nil {
			a.setNotice("err", "PC 3D 转换登录态校验失败")
			return
		}
		a.setNotice("ok", "PC 3D 转换已验证 B 站登录态")
	}()
}

func (a *App) ClearBiliSession() {
	a.stopQRLogin()
	a.stopPairing()
	go func() {
		a.authMu.Lock()
		defer a.authMu.Unlock()
		err := syncpush.ClearSession()
		a.mu.Lock()
		a.biliSession = syncpush.BiliSession{}
		managed := a.spatialManager.ManagedRunning()
		client := a.spatialClient
		a.mu.Unlock()
		if managed {
			ctx, cancel := context.WithTimeout(context.Background(), 8*time.Second)
			defer cancel()
			if e := client.ClearAuth(ctx); e != nil {
				a.setNotice("err", "PC 3D 转换注销失败，请重试清除")
				return
			}
		}
		switch {
		case err != nil:
			a.setNotice("err", "本机加密凭据清除失败，请重试")
		case !managed:
			a.setNotice("warn", "本机凭据已清除，启动托管的 PC 3D 转换后可再次清除服务凭据")
		default:
			a.setNotice("info", "本机和 PC 3D 转换已退出登录")
		}
	}()
}
