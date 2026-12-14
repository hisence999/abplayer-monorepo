package uiapp

import (
	"bytes"
	"image/png"
	"os"
	"path/filepath"
	"testing"
	"time"

	"github.com/egoist/mygo/ui"
)

func TestBrandIconsEmbeddedAndValid(t *testing.T) {
	if brandDesktopSVG == nil || brandApkSVG == nil {
		t.Fatal("embedded brand SVGs must be parsed")
	}
	w, h := brandDesktopSVG.Size()
	if w != 512 || h != 512 {
		t.Fatalf("unexpected desktop SVG size: %gx%g", w, h)
	}
	aw, ah := brandApkSVG.Size()
	if aw != 512 || ah != 512 {
		t.Fatalf("unexpected apk SVG size: %gx%g", aw, ah)
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(DesktopWindowIconPNG))
	if err != nil {
		t.Fatalf("decode embedded window icon PNG: %v", err)
	}
	if cfg.Width != 256 || cfg.Height != 256 {
		t.Fatalf("expected 256x256 window icon PNG, got %dx%d", cfg.Width, cfg.Height)
	}
}

func TestWelcomeIntroBackgroundStopsAnimation(t *testing.T) {
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = false
	a.onboard.step = obWelcome

	views := 0
	tester := ui.NewTester(func(c *ui.Context) {
		views++
		a.renderRoot(c)
	}, 960, 650)

	// Active window animates cleanly during opening and settles into low-cost repaint mode.
	tester.Advance(400 * time.Millisecond)
	if !tester.FramePending() {
		t.Fatal("welcome intro should animate while window is active")
	}

	// Inactive window must immediately cease scheduling frames.
	tester.SetWindowActive(false)
	tester.Advance(100 * time.Millisecond)
	views = 0
	tester.Advance(2 * time.Second)
	if views != 0 || tester.FramePending() {
		t.Fatalf("inactive welcome window kept scheduling frames: views=%d pending=%v", views, tester.FramePending())
	}

	// Hidden window must also schedule zero frames.
	tester.SetWindowActive(true)
	tester.SetWindowHidden(true)
	tester.Advance(100 * time.Millisecond)
	views = 0
	tester.Advance(2 * time.Second)
	if views != 0 || tester.FramePending() {
		t.Fatalf("hidden welcome window kept scheduling frames: views=%d pending=%v", views, tester.FramePending())
	}
}

func TestWelcomeIntroReplayAndInteractiveFlow(t *testing.T) {
	a := newPairingTestApp(t)
	a.settings.OnboardingDone = false
	a.onboard.step = obWelcome

	tester := ui.NewTester(a.View(), 960, 650)
	tester.Advance(80 * time.Millisecond)
	firstStart := a.onboard.welcomeStart
	if firstStart.IsZero() {
		t.Fatal("welcomeStart was not initialized")
	}

	if err := tester.Click("重播动画"); err != nil {
		t.Fatalf("click replay: %v", err)
	}
	tester.Frame()
	if !a.onboard.welcomeStart.After(firstStart) {
		t.Fatalf("replay did not reset welcomeStart: first=%v after=%v", firstStart, a.onboard.welcomeStart)
	}

	// Hovering a feature card updates stage focus without blocking start.
	if rect, ok := tester.Find("实时 3D 转换"); ok {
		tester.Move(rect.X+rect.W/2, rect.Y+rect.H/2)
		tester.Frame()
		if a.onboard.welcomeHover != 1 {
			t.Fatalf("expected hover focus 1, got %d", a.onboard.welcomeHover)
		}
	} else {
		t.Fatalf("missing feature card text: %v", tester.Texts())
	}

	// Primary CTA works immediately at any point during the animation.
	if err := tester.Click("开始"); err != nil {
		t.Fatalf("click start: %v", err)
	}
	tester.Frame()
	if a.onboard.step != obPrepare {
		t.Fatalf("expected obPrepare after clicking start, got %v", a.onboard.step)
	}
}

func TestWelcomeIntroStoryboardSnapshots(t *testing.T) {
	outDir := os.Getenv("ABP_WELCOME_PREVIEW_DIR")

	a := newMockVisualApp()
	a.settings.OnboardingDone = false
	a.onboard.step = obWelcome
	a.onboard.welcomeHover = -1

	tester := ui.NewTester(a.View(), 960, 650)
	if outDir != "" {
		tester.SetScale(1.5)
	}

	save := func(name string) {
		t.Helper()
		img := tester.Image()
		if img == nil || img.Bounds().Dx() == 0 || img.Bounds().Dy() == 0 {
			t.Fatalf("empty image for %s", name)
		}
		if outDir == "" {
			return
		}
		if err := os.MkdirAll(outDir, 0o755); err != nil {
			t.Fatalf("mkdir %s: %v", outDir, err)
		}
		f, err := os.Create(filepath.Join(outDir, name+".png"))
		if err != nil {
			t.Fatalf("create %s: %v", name, err)
		}
		err = png.Encode(f, img)
		_ = f.Close()
		if err != nil {
			t.Fatalf("encode %s: %v", name, err)
		}
	}

	if outDir == "" {
		// Fast CI verification: jump directly across start, settled, and min-size without simulating 100 intermediate frames.
		tester.Frame()
		save("01_t0000_open")
		a.onboard.welcomeStart = tester.Now().Add(-2400 * time.Millisecond)
		tester.Frame()
		save("04_t2350_settled")
		tester.SetSize(820, 540)
		tester.Frame()
		save("06_minsize_820x540")
		return
	}

	// Full HiDPI storyboard export when ABP_WELCOME_PREVIEW_DIR is explicitly set.
	tester.Frame()
	save("01_t0000_open")

	tester.Advance(550 * time.Millisecond)
	save("02_t0550_sweep")

	tester.Advance(700 * time.Millisecond)
	save("03_t1250_split")

	tester.Advance(1100 * time.Millisecond)
	save("04_t2350_settled")

	if rect, ok := tester.Find("实时 3D 转换"); ok {
		tester.Move(rect.X+rect.W/2, rect.Y+rect.H/2)
		tester.Advance(380 * time.Millisecond)
		save("05_hover_3d")
	}

	tester.Move(10, 10)
	tester.SetSize(820, 540)
	tester.Advance(300 * time.Millisecond)
	save("06_minsize_820x540")

	// Also snapshot the main top dock with the new brand icon.
	a.settings.OnboardingDone = true
	a.tab = TabPCFolders
	tester.SetSize(960, 650)
	tester.Advance(200 * time.Millisecond)
	save("07_main_topdock")
}
