package uiapp

import (
	_ "embed"

	"github.com/egoist/mygo/ui"
)

var (
	//go:embed assets/abplayer-desktop.svg
	brandDesktopSVGBytes []byte

	//go:embed assets/abplayer-apk.svg
	brandApkSVGBytes []byte

	// DesktopWindowIconPNG is the 256x256 pre-rasterized desktop icon used for
	// the native Windows window & taskbar icon via win.SetIcon.
	//go:embed assets/abplayer-desktop.png
	DesktopWindowIconPNG []byte

	brandDesktopSVG = ui.MustParseSVG(brandDesktopSVGBytes)
	brandApkSVG     = ui.MustParseSVG(brandApkSVGBytes)
)
