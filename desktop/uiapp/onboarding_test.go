package uiapp

import (
	"testing"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/adb"
	"ab-player-desktop/internal/apk"
	"ab-player-desktop/internal/config"
)

func click(t *testing.T, tester *ui.Tester, label string) {
	t.Helper()
	if err := tester.Click(label); err != nil {
		t.Fatalf("click %q: %v %v", label, err, tester.Texts())
	}
	tester.Frame()
}

func TestOnboardingWalkthroughWithSkips(t *testing.T) {
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = false
	// No network, child processes or pairing: a release is known, the
	// library is skipped and nothing is left to sync.
	a.releaseInfo = &apk.ReleaseInfo{TagName: "v0"}
	a.onboard.skipLibrary = true
	tester := ui.NewTester(a.View(), 820, 540)
	if !tester.HasText("欢迎使用 ABPlayer") || tester.HasText("缓存管理") {
		t.Fatal("guide must replace the pages", tester.Texts())
	}
	click(t, tester, "开始")
	if a.onboard.step != obPrepare || !tester.HasText("正在检查") {
		t.Fatal("prepare page", tester.Texts())
	}
	click(t, tester, "继续")
	if a.onboard.step != obPrepare {
		t.Fatal("continued before the checks finished")
	}
	a.tools = toolChecks{checked: true, ffmpeg: true, ffprobe: true}
	tester.Frame()
	if !tester.HasText("修复并检测") {
		t.Fatal("missing ADB repair action", tester.Texts())
	}
	click(t, tester, "继续")
	if a.onboard.step != obPrepare {
		t.Fatal("continued while ADB was unavailable")
	}
	a.tools.adb = true
	tester.Frame()
	click(t, tester, "继续")
	if a.onboard.step != obHeadset || !tester.HasText("正在等待数据线连接") {
		t.Fatal("headset page", tester.Texts())
	}
	if tester.HasText("暂不连接") {
		t.Fatal("skip-headset option must be removed", tester.Texts())
	}
	click(t, tester, "继续")
	if a.onboard.step != obHeadset {
		t.Fatal("continued without a headset")
	}
	a.devices = []adb.Device{{Model: "Meta Quest 3", Serial: "usb-1", State: "device", Installed: true, AppVer: "1.2.1", AppCode: 5}}
	a.releaseInfo = &apk.ReleaseInfo{TagName: "v1.2.1", APKAsset: &apk.ReleaseAsset{Version: "1.2.1", VersionCode: 5}}
	tester.Frame()
	click(t, tester, "继续")
	if a.onboard.step != obInstall || !tester.HasText("头显已是最新版本") {
		t.Fatal("install page", tester.Texts())
	}
	click(t, tester, "继续")
	if a.onboard.step != obLibrary || !tester.HasText("跳过电脑共享") || tester.HasText("AVM 片匣") || tester.HasText("仅本机访问") {
		t.Fatal("library page", tester.Texts())
	}
	click(t, tester, "继续")
	if a.onboard.step != obAvm || !a.settings.LibraryDisabled {
		t.Fatal("library skip not kept or did not enter AVM step")
	}
	if !tester.HasText("AVM 片匣依赖电脑共享服务") {
		t.Fatal("AVM must follow the library skip", tester.Texts())
	}
	click(t, tester, "继续")
	if a.onboard.step != obSpatial || !tester.HasText("PC 3D 转换依赖电脑共享服务") {
		t.Fatal("3D must follow the library skip", tester.Texts())
	}
	a.biliSession.LoggedIn, a.biliSession.Username = true, "观众"
	click(t, tester, "继续")
	if a.onboard.step != obBili || !tester.HasText("已登录 B 站") {
		t.Fatal("bili page", tester.Texts())
	}
	click(t, tester, "返回")
	if a.onboard.step != obSpatial {
		t.Fatal("back")
	}
	click(t, tester, "继续")
	a.biliSession.LoggedIn = false
	tester.Frame()
	click(t, tester, "跳过")
	if a.onboard.step != obSync || !tester.HasText("暂无需要同步的内容") || tester.HasText("稍后同步") || a.pushBusy {
		t.Fatal("sync page", tester.Texts())
	}
	if a.settings.PushAvm || a.settings.PushSpatial || a.settings.PushBilibili || a.settings.AvmEnabled {
		t.Fatal("skipped items must not be sent")
	}
	// Skipped AVM finishes directly on obSync without entering obReady or opening AVM Web.
	var opened []string
	a.openURL = func(url string) error {
		opened = append(opened, url)
		return nil
	}
	click(t, tester, "完成")
	a.saves.Wait()
	stored, err := config.Load()
	if err != nil || !stored.OnboardingDone || !stored.LibraryDisabled || stored.AvmEnabled || len(opened) != 0 || a.tab != TabPCFolders || !tester.HasText("视频文件夹") {
		t.Fatal("guide not finished directly without opening AVM Web", err, opened, tester.Texts())
	}
	a.restartOnboarding()
	tester.Frame()
	if a.onboard.step != obWelcome || !a.onboard.skipLibrary || !tester.HasText("欢迎使用 ABPlayer") {
		t.Fatal("guide cannot be rerun")
	}
}

func TestLibraryAutoStartPolicy(t *testing.T) {
	cfg := config.Settings{AvmDir: `C:\avm`}
	if !autoStartsLibrary(cfg) {
		t.Fatal("library should start with the desktop")
	}
	cfg.LibraryDisabled = true
	if autoStartsLibrary(cfg) {
		t.Fatal("skipped library started")
	}
	cfg.LibraryDisabled, cfg.StagingID = false, config.NewUUID()
	if autoStartsLibrary(cfg) {
		t.Fatal("acceptance snapshot started by itself")
	}
}

func TestGpuProfileChoice(t *testing.T) {
	a := newPairingTestApp(t)
	a.tab = TabSpatial
	a.spatialHealth.GPU, a.spatialHealth.GPUProfile = "NVIDIA GeForce RTX 4070", "Tier 2 · Balanced"
	tester := ui.NewTester(a.View(), 960, 650)
	if !tester.HasText("当前 RTX 4070 · 均衡") || a.settings.GpuProfile != "auto" {
		t.Fatal(tester.Texts())
	}
	click(t, tester, "轻量")
	a.saves.Wait()
	stored, _ := config.Load()
	if a.settings.GpuProfile != "lite" || stored.GpuProfile != "lite" || !tester.HasText("重启 3D 转换后生效") {
		t.Fatal("profile not applied", a.settings.GpuProfile, tester.Texts())
	}
}

func TestPhotoModelIsIndependentOfVideo(t *testing.T) {
	a := newPairingTestApp(t)
	a.tab = TabSpatial
	a.settings.GpuProfile = "lite"
	a.spatialManager.RefreshModels()
	tester := ui.NewTester(a.View(), 960, 760)
	if !tester.HasText("视频 3D 模型") || !tester.HasText("图片 3D 模型") || !tester.HasText("AI 字幕模型") ||
		!tester.HasText("DA3Mono-Large") || tester.HasText("Depth Anything V2 Small") {
		t.Fatal(tester.Texts())
	}
	click(t, tester, "标准 V2（轻量）")
	a.saves.Wait()
	stored, err := config.Load()
	if err != nil || stored.PhotoModel != "v2" || stored.GpuProfile != "lite" || a.gpuProfilePending ||
		!tester.HasText("Depth Anything V2 Small") || tester.HasText("DA3Mono-Large") {
		t.Fatal("photo selection or video profile", err, tester.Texts())
	}
	click(t, tester, "均衡")
	a.saves.Wait()
	stored, err = config.Load()
	if err != nil || stored.PhotoModel != "v2" || stored.GpuProfile != "balanced" {
		t.Fatal("video changed photo model", err)
	}
	click(t, tester, "精细 V3（推荐）")
	a.saves.Wait()
	stored, err = config.Load()
	if err != nil || stored.PhotoModel != "v3" || stored.GpuProfile != "balanced" {
		t.Fatal("photo did not switch back independently", err)
	}
}

func TestOnboardingPrepareMirrorAndError(t *testing.T) {
	t.Run("with proxy starts disabled and toggles on", func(t *testing.T) {
		t.Setenv("HTTPS_PROXY", "http://127.0.0.1:7897")
		a := newPairingTestApp(t)
		a.settings.OnboardingDone = false
		a.settings.AvmDir = ""
		a.avmOnline = false
		a.onboard.step = obPrepare
		a.tools = toolChecks{checked: true, adb: true, ffmpeg: true, ffprobe: true}
		a.power[TabAvm].failure = "依赖安装失败: exit status 1 connection timed out"
		tester := ui.NewTester(a.View(), 820, 540)
		if !tester.HasText("下载镜像") || !tester.HasText("下载运行环境失败") || !tester.HasText("重试") {
			t.Fatal("prepare screen missing mirror, friendly error or retry", tester.Texts())
		}
		if a.settings.DownloadMirror {
			t.Fatal("mirror should start disabled when proxy is configured")
		}
		click(t, tester, "下载镜像")
		a.saves.Wait()
		if !a.settings.DownloadMirror || !tester.HasText("PyPI") {
			t.Fatal("mirror toggle did not activate in onboarding", tester.Texts())
		}
	})
	t.Run("without proxy auto-enables mirror seamlessly", func(t *testing.T) {
		for _, k := range []string{"HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"} {
			t.Setenv(k, "")
		}
		a := newPairingTestApp(t)
		a.settings.OnboardingDone = false
		a.onboard.step = obPrepare
		a.tools = toolChecks{checked: true, adb: true, ffmpeg: true, ffprobe: true}
		tester := ui.NewTester(a.View(), 820, 540)
		if !a.settings.DownloadMirror || !tester.HasText("未检测到代理，已自动开启国内镜像") || !tester.HasText("PyPI") {
			t.Fatal("mirror should auto-enable without proxy in onboarding", tester.Texts())
		}
	})
}

func TestOnboardingSpatialAndSyncHints(t *testing.T) {
	a := guideWithQuest(t)
	a.onboard.step = obSpatial
	tester := ui.NewTester(a.View(), 820, 540)
	if !tester.HasText("端侧 3D") || !tester.HasText("硬盘空间") || tester.HasText("PyTorch") {
		t.Fatal("spatial guide copy missing on-device 3D / storage explanation", tester.Texts())
	}
	a.onboard.skip3D = false
	tester.Frame()
	if !tester.HasText("视频 3D · VDA + MLBW") || !tester.HasText("图片 3D · DA3 / V2") || !tester.HasText("AI 字幕 · Whisper") || tester.HasText("PyTorch") {
		t.Fatal("spatial guide info panel missing technical notes or leaked PyTorch", tester.Texts())
	}
	a.onboard.step = obSync
	a.settings.PushAvm = true
	a.pushBusy = true
	tester.Frame()
	if !tester.HasText("按一下电源键点亮") {
		t.Fatal("USB sync page missing wake button hint", tester.Texts())
	}
}

func TestOnboardingHeadsetUnauthorizedGuidanceAndActions(t *testing.T) {
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = false
	a.onboard.step = obHeadset
	a.tools = toolChecks{checked: true, adb: true, ffmpeg: true, ffprobe: true}
	a.devices = []adb.Device{{Serial: "2G0YC1ZF7J09LH", State: "unauthorized"}}
	tester := ui.NewTester(a.View(), 820, 540)
	for _, want := range []string{"已识别", "头显没弹出「允许 USB 调试」？", "允许管理文件传输", "重启一次 Quest 3", "重新请求授权", "重置密钥重连"} {
		if !tester.HasText(want) {
			t.Fatalf("missing %q in unauthorized guidance: %v", want, tester.Texts())
		}
	}
	if !a.needsFastHeadsetPollLocked() {
		t.Fatal("headset step should keep fast polling active")
	}
	a.devices = []adb.Device{{Serial: "2G0YC1ZF7J09LH", State: "device", Model: "Meta Quest 3", Product: "eureka"}}
	tester.Frame()
	if tester.HasText("重置密钥重连") || !tester.HasText("Meta Quest 3 已授权") {
		t.Fatalf("guidance should disappear once authorized: %v", tester.Texts())
	}
}
