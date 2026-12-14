package uiapp

import "github.com/egoist/mygo/ui"

// Palette holds the flat white tokens shared by every page. Surfaces are
// opaque: the window has no system backdrop material behind it.
type Palette struct {
	Theme *ui.Theme

	Canvas ui.Color

	// Top navigation segmented control
	DockBg       ui.Color
	DockBorder   ui.Color
	DockPill     ui.Color
	DockPillEdge ui.Color
	DockShadow   ui.Color

	// Content cards and sheets
	Card       ui.Color
	CardBorder ui.Color
	ModalBg    ui.Color
	ModalScrim ui.Color

	// Controls & tracks
	PillBg     ui.Color
	PillHover  ui.Color
	PillBorder ui.Color
	PillShadow ui.Color
	HoverFill  ui.Color
	SubtleBg   ui.Color
	Divider    ui.Color
	TrackBg    ui.Color
	TrackMid   ui.Color
	TrackFill  ui.Color

	// Typography & accents
	TextPrimary   ui.Color
	TextSecondary ui.Color
	TextMuted     ui.Color
	Accent        ui.Color
	AccentText    ui.Color
	AccentSoft    ui.Color
	StatusOK       ui.Color
	StatusOKBg     ui.Color
	StatusOKBorder ui.Color
	StatusWarn     ui.Color
	StatusWarnBg   ui.Color
	StatusWarnBdr  ui.Color
	StatusErr      ui.Color
	StatusIdle     ui.Color
}

// NewPalette returns the white minimal palette.
func NewPalette() Palette {
	text := ui.RGB(29, 29, 31)
	secondary := ui.RGB(110, 110, 115)
	muted := ui.RGB(142, 142, 147)
	accent := ui.RGB(0, 113, 227)
	border := ui.RGB(222, 225, 230)

	t := ui.LightTheme()
	t.Font = "Microsoft YaHei UI, Segoe UI Variable Text, Segoe UI"
	t.FontSize = 13
	t.Radius = 10
	t.Background = ui.RGB(255, 255, 255)
	t.Surface = ui.RGB(255, 255, 255)
	t.SurfaceHover = ui.RGB(244, 245, 247)
	t.SurfacePressed = ui.RGB(236, 237, 240)
	t.Border = border
	t.Text = text
	t.TextMuted = secondary
	t.Accent = accent
	t.AccentHover = ui.RGB(0, 102, 204)
	t.AccentPressed = ui.RGB(0, 90, 184)
	t.AccentText = ui.RGB(255, 255, 255)

	return Palette{
		Theme:         t,
		Canvas:        ui.RGB(255, 255, 255),
		DockBg:        ui.RGB(242, 243, 246),
		DockBorder:    ui.RGB(234, 235, 239),
		DockPill:      ui.RGB(255, 255, 255),
		DockPillEdge:  ui.RGBA(0, 0, 0, 0.06),
		DockShadow:    ui.RGBA(0, 0, 0, 0.08),
		Card:          ui.RGB(247, 248, 250),
		CardBorder:    ui.RGB(234, 235, 239),
		ModalBg:       ui.RGB(255, 255, 255),
		ModalScrim:    ui.RGBA(0, 0, 0, 0.18),
		PillBg:        ui.RGB(255, 255, 255),
		PillHover:     ui.RGB(244, 245, 247),
		PillBorder:    border,
		PillShadow:    ui.RGBA(0, 0, 0, 0.05),
		HoverFill:     ui.RGBA(0, 0, 0, 0.045),
		SubtleBg:      ui.RGB(242, 243, 246),
		Divider:       ui.RGB(236, 237, 240),
		TrackBg:       ui.RGB(232, 234, 238),
		TrackMid:      accent.Alpha(0.25),
		TrackFill:     accent,
		TextPrimary:   text,
		TextSecondary: secondary,
		TextMuted:     muted,
		Accent:        accent,
		AccentText:    ui.RGB(255, 255, 255),
		AccentSoft:    accent.Alpha(0.10),
		StatusOK:       ui.RGB(40, 160, 72),
		StatusOKBg:     ui.RGB(241, 251, 243),
		StatusOKBorder: ui.RGB(191, 230, 201),
		StatusWarn:     ui.RGB(196, 120, 0),
		StatusWarnBg:   ui.RGB(255, 249, 238),
		StatusWarnBdr:  ui.RGB(243, 217, 168),
		StatusErr:      ui.RGB(215, 40, 40),
		StatusIdle:     ui.RGB(174, 174, 178),
	}
}

func clamp01(v float32) float32 {
	if v < 0 {
		return 0
	}
	if v > 1 {
		return 1
	}
	return v
}
