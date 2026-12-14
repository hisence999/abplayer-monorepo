package uiapp

import (
	"fmt"
	"math"
	"time"

	"github.com/egoist/mygo/ui"

	"ab-player-desktop/internal/qrcode"
)

var (
	// Tactile spring & crisp linear motion presets (referencing gdirect-mygo)
	springDock  = ui.Animation{Spring: ui.SpringOptions{Duration: 360 * time.Millisecond, Bounce: 0.15}}
	springPill  = ui.Animation{Spring: ui.SpringOptions{Duration: 320 * time.Millisecond, Bounce: 0.13}}
	springDrop  = ui.Animation{Spring: ui.SpringOptions{Duration: 280 * time.Millisecond, Bounce: 0.10}}
	springMorph = ui.Animation{Spring: ui.SpringOptions{Duration: 520 * time.Millisecond, Bounce: 0.08}}
	linearBar   = ui.Animation{Duration: 160 * time.Millisecond, Ease: ui.Linear}
	hoverEase   = ui.Animation{Duration: 120 * time.Millisecond, Ease: ui.EaseOut}
)

// surfaceCard renders a flat light-gray panel with a hairline border.
func surfaceCard(c *ui.Context, pal Palette, radius float32, pad ...float32) ui.Element {
	col := ui.Column(c).
		Radius(radius).
		Background(pal.Card).
		Border(1, pal.CardBorder)
	if len(pad) > 0 {
		col.Padding(pad...)
	}
	return col
}

// pillButton draws a crisp rounded button: filled accent for the primary action,
// white with a hairline border otherwise.
func pillButton(c *ui.Context, key string, pal Palette, icon *ui.SVG, label string, accent bool, disabled bool) bool {
	return sizedPillButton(c, key, pal, icon, label, accent, disabled, 32, 13, 12.5)
}

// largePillButton is the guide's footer button.
func largePillButton(c *ui.Context, key string, pal Palette, label string, accent bool, disabled bool) bool {
	return sizedPillButton(c, key, pal, nil, label, accent, disabled, 38, 24, 13.5)
}

func sizedPillButton(c *ui.Context, key string, pal Palette, icon *ui.SVG, label string, accent, disabled bool, h, padX, font float32) bool {
	rad := min(float32(9), h/2)
	if h >= 36 {
		rad = 10
	}
	el := ui.ButtonBase(c.Key(key)).Disabled(disabled).Label(label).
		Height(h).
		Padding(0, padX).
		Gap(6).
		Radius(rad).
		AlignItems(ui.Center).
		Justify(ui.Center)
	if !disabled {
		el.Cursor(ui.CursorPointer)
	}

	hov := clamp01(el.AnimateTo("hov", boolFloat(!disabled && el.Hovered()), hoverEase))
	el.Draw(func(p *ui.Painter, r ui.Rect) {
		switch {
		case disabled:
			p.Fill(r, pal.SubtleBg, rad)
		case accent:
			p.Fill(r, pal.Accent, rad)
			if hov > 0.01 {
				p.Fill(r, ui.RGBA(0, 0, 0, 0.10*hov), rad)
			}
		default:
			p.Fill(r, pal.PillBg, rad)
			if hov > 0.01 {
				p.Fill(r, pal.PillHover.Alpha(hov), rad)
			}
			p.Stroke(r, pal.PillBorder, rad, 1)
		}
	})

	textColor := pal.TextPrimary
	weight := 500
	if disabled {
		textColor = pal.TextMuted
	} else if accent {
		textColor = pal.AccentText
		weight = 600
	}
	el.Children(func() {
		if icon != nil {
			ui.Icon(c, icon).Size(14, 14).TextColor(textColor)
		}
		if label != "" {
			ui.Text(c, label).FontSize(font).FontWeight(weight).SingleLine().TextColor(textColor)
		}
	})
	return !disabled && el.Clicked()
}

// renderPageHeader draws a consistent page title, brief description and optional
// right-aligned status or primary action controls.
func renderPageHeader(c *ui.Context, pal Palette, key, title, subtitle string, right func()) {
	ui.Row(c.Key(key)).FillWidth().AlignItems(ui.Center).Gap(16).Children(func() {
		ui.Column(c).Grow(1).Gap(3).Children(func() {
			ui.Text(c, title).FontSize(20).FontWeight(700).TextColor(pal.TextPrimary).SingleLine()
			if subtitle != "" {
				ui.Text(c, subtitle).FontSize(12.5).TextColor(pal.TextSecondary).SingleLine().Tooltip(subtitle)
			}
		})
		if right != nil {
			right()
		}
	})
}

type segChoice struct {
	id, label string
}

// renderSegmentedChoices draws a restrained light-gray segmented control so option
// toggles don't compete with the page's primary blue CTA.
func renderSegmentedChoices(c *ui.Context, pal Palette, key string, items []segChoice, current string, onPick func(string)) {
	ui.Row(c.Key(key)).
		Padding(3).
		Gap(2).
		Radius(9).
		AlignItems(ui.Center).
		Background(pal.SubtleBg).
		Border(1, pal.CardBorder).
		Children(func() {
			for _, it := range items {
				selected := it.id == current
				btn := ui.ButtonBase(c.Key(key+"-"+it.id)).
					Label(it.label).
					Height(26).
					Padding(0, 11).
					Radius(7).
					Center().
					Cursor(ui.CursorPointer)
				hov := clamp01(btn.AnimateTo("hov", boolFloat(!selected && btn.Hovered()), hoverEase))
				btn.Draw(func(p *ui.Painter, r ui.Rect) {
					if selected {
						p.Shadow(r, 7, 0, 1, 3, 0, pal.PillShadow)
						p.Fill(r, pal.PillBg, 7)
						p.Stroke(r, pal.DockPillEdge, 7, 1)
					} else if hov > 0.01 {
						p.Fill(r, pal.HoverFill.Alpha(float32(pal.HoverFill.A)/255.0*hov), 7)
					}
				})
				fg := pal.TextSecondary
				weight := 500
				if selected {
					fg, weight = pal.Accent, 600
				} else if btn.Hovered() {
					fg = pal.TextPrimary
				}
				btn.Children(func() {
					ui.Text(c, it.label).FontSize(12).FontWeight(weight).SingleLine().TextColor(fg)
				})
				if btn.Clicked() && !selected {
					onPick(it.id)
				}
			}
		})
}

// iconGhostButton draws a minimal square graphic icon button with smooth hover frost fill.
func iconGhostButton(c *ui.Context, key string, pal Palette, icon *ui.SVG, tip string, tint ui.Color, active bool) bool {
	return spinIconGhostButton(c, key, pal, icon, tip, tint, active, false)
}

// spinIconGhostButton draws a square icon button that optionally spins its SVG icon
// smoothly while a request is in flight (zero idle redraws when spinning is false).
func spinIconGhostButton(c *ui.Context, key string, pal Palette, icon *ui.SVG, tip string, tint ui.Color, active, spinning bool) bool {
	btn := ui.ButtonBase(c.Key(key)).Label(tip).
		Disabled(spinning).
		Size(29, 29).
		Radius(9).
		Center().
		Tooltip(tip)
	if !spinning {
		btn.Cursor(ui.CursorPointer)
	}
	lit := active || spinning
	hov := clamp01(btn.AnimateTo("hov", boolFloat((!spinning && btn.Hovered()) || lit), hoverEase))
	btn.Draw(func(p *ui.Painter, r ui.Rect) {
		if hov > 0.01 {
			fill := pal.HoverFill.Alpha(float32(pal.HoverFill.A) / 255.0 * hov)
			if tint.A > 0 && lit {
				fill = tint.Alpha(0.16 * hov)
			}
			p.Fill(r, fill, 9)
		}
	})
	ic := pal.TextSecondary
	if tint.A > 0 && (lit || (!spinning && btn.Hovered())) {
		ic = tint
	}
	var deg float32
	if animate(c, spinning) {
		c.After(33 * time.Millisecond)
		deg = float32(math.Mod(float64(c.Now().UnixMilli())/850.0, 1.0) * 360.0)
	}
	btn.Children(func() {
		el := ui.Icon(c, icon).Size(14, 14).TextColor(ic)
		if spinning {
			el.Rotate(deg)
		}
	})
	return !spinning && btn.Clicked()
}

// WindowActive and WindowHidden subscribe the view to visibility changes.
// Background windows still receive progress updates from the slower pollers.
func animate(c *ui.Context, active bool) bool {
	return active && c.WindowActive() && !c.WindowHidden()
}

// drawDualLinearBar paints a sleek linear dual-layer progress bar (download underlay + buffer/convert foreground + live scan shimmer).
func drawDualLinearBar(c *ui.Context, key string, pal Palette, downloadPct, mainPct float32, active bool, h float32, accent ui.Color) {
	box := ui.Box(c.Key(key)).FillWidth().Height(h)
	dlAnim := clamp01(box.AnimateTo("dl", clamp01(downloadPct), linearBar))
	mainAnim := clamp01(box.AnimateTo("main", clamp01(mainPct), linearBar))
	phase := float32(0)
	active = animate(c, active)
	if active {
		c.After(33 * time.Millisecond)
		phase = float32(math.Mod(float64(c.Now().UnixMilli())/1300.0, 1.0))
	}
	box.Draw(func(p *ui.Painter, r ui.Rect) {
		rad := r.H / 2
		p.Fill(r, pal.TrackBg, rad)
		if dlAnim > 0.005 {
			w := max(r.H, r.W*dlAnim)
			p.Fill(ui.Rect{X: r.X, Y: r.Y, W: w, H: r.H}, pal.TrackMid, rad)
		}
		if mainAnim > 0.005 {
			w := max(r.H, r.W*mainAnim)
			col := pal.TrackFill
			if accent.A > 0 {
				col = accent
			}
			p.Fill(ui.Rect{X: r.X, Y: r.Y, W: w, H: r.H}, col, rad)
		}
		if active {
			scanW := r.W * 0.22
			scanX := r.X + (r.W+scanW)*phase - scanW
			x0 := max(r.X, scanX)
			x1 := min(r.X+r.W, scanX+scanW)
			if x1 > x0 {
				p.Fill(ui.Rect{X: x0, Y: r.Y, W: x1 - x0, H: r.H}, pal.TextPrimary.Alpha(0.28), rad)
			}
		}
	})
}

// drawProgressRing paints a crisp circular ring animated linearly via ui.Path.Trim.
func drawProgressRing(c *ui.Context, key string, pal Palette, size, stroke, progress float32, color ui.Color, active bool, center func()) {
	box := ui.Box(c.Key(key)).Size(size, size).Center()
	anim := clamp01(box.AnimateTo("ring", clamp01(progress), linearBar))
	active = animate(c, active) && anim <= 0.005
	if active {
		c.After(33 * time.Millisecond)
	}
	box.Draw(func(p *ui.Painter, r ui.Rect) {
		cx, cy := r.X+r.W/2, r.Y+r.H/2
		rad := (min(r.W, r.H) - stroke*2) / 2
		var track ui.Path
		track.Circle(cx, cy, rad)
		p.StrokePath(&track, stroke, pal.TrackBg)

		if anim > 0.005 {
			var fg ui.Path
			fg.Circle(cx, cy, rad).Cap(ui.RoundCap).Trim(0, anim)
			p.StrokePath(&fg, stroke, color)
		} else if active {
			t := float32(math.Mod(float64(c.Now().UnixMilli())/1400.0, 1.0))
			var spin ui.Path
			spin.Circle(cx, cy, rad).Cap(ui.RoundCap).Trim(t, min(1, t+0.26))
			p.StrokePath(&spin, stroke, color)
		}
	})
	if center != nil {
		box.Children(center)
	}
}

// drawSparkline paints a restrained live FPS/throughput curve (referencing gdirect-mygo).
func drawSparkline(c *ui.Context, key string, pal Palette, values []float64, height float32, color ui.Color) {
	ui.Box(c.Key(key)).FillWidth().Height(height).Draw(func(p *ui.Painter, r ui.Rect) {
		for _, frac := range []float32{0.0, 0.5, 1.0} {
			p.Fill(ui.Rect{X: r.X, Y: r.Y + (r.H-1)*frac, W: r.W, H: 1}, pal.Divider, 0)
		}
		if len(values) < 2 {
			return
		}
		peak := 1.0
		for _, v := range values {
			if v > peak {
				peak = v
			}
		}
		var line, area ui.Path
		area.MoveTo(r.X, r.Y+r.H-1)
		denom := float32(len(values) - 1)
		for i, v := range values {
			x := r.X + r.W*float32(i)/denom
			y := r.Y + r.H - 2 - float32(v/peak)*(r.H-6)
			if i == 0 {
				line.MoveTo(x, y)
			} else {
				line.LineTo(x, y)
			}
			area.LineTo(x, y)
		}
		area.LineTo(r.X+r.W, r.Y+r.H-1).Close()
		p.FillPath(&area, color.Alpha(0.11))
		p.StrokePath(&line, 1.5, color.Alpha(0.85))
	})
}

// drawWaveform paints a minimalist 4-bar service heartbeat indicator.
func drawWaveform(c *ui.Context, key string, pal Palette, running bool, color ui.Color) {
	running = animate(c, running)
	box := ui.Box(c.Key(key)).Size(42, 42).Radius(12).Background(pal.SubtleBg).Border(1, pal.CardBorder)
	if running {
		c.After(55 * time.Millisecond)
	}
	now := float64(c.Now().UnixMilli()) / 420.0
	box.Draw(func(p *ui.Painter, r ui.Rect) {
		barW := float32(3.2)
		gap := float32(3.8)
		totalW := barW*4 + gap*3
		x0 := r.X + (r.W-totalW)/2
		maxH := float32(19)
		baseY := r.Y + r.H - 11
		for i := 0; i < 4; i++ {
			frac := float32(0.24)
			if running {
				s := math.Sin(now + float64(i)*1.15)
				frac = float32(0.35 + 0.65*(0.5+0.5*s))
			}
			bh := maxH * frac
			bar := ui.Rect{X: x0 + float32(i)*(barW+gap), Y: baseY - bh, W: barW, H: bh}
			col := pal.StatusIdle.Alpha(0.5)
			if running {
				col = color.Alpha(0.88)
			}
			p.Fill(bar, col, barW/2)
		}
	})
}

// drawLinkBeam paints an animated dashed vector beam between PC and Quest 3 nodes.
func drawLinkBeam(c *ui.Context, key string, pal Palette, active, done bool, color ui.Color) {
	active = animate(c, active)
	box := ui.Box(c.Key(key)).Grow(1).Height(22)
	if active {
		c.After(33 * time.Millisecond)
	}
	offset := float32(math.Mod(float64(c.Now().UnixMilli())/18.0, 24.0))
	box.Draw(func(p *ui.Painter, r ui.Rect) {
		y := r.Y + r.H/2
		var base ui.Path
		base.MoveTo(r.X+4, y).LineTo(r.X+r.W-4, y).Cap(ui.RoundCap)
		p.StrokePath(&base, 1.5, pal.TrackBg)

		var fg ui.Path
		fg.MoveTo(r.X+4, y).LineTo(r.X+r.W-4, y).Cap(ui.RoundCap)
		switch {
		case active:
			fg.Dash(-offset, 10, 14)
			p.StrokePath(&fg, 2.2, color)
		case done:
			p.StrokePath(&fg, 2.0, pal.StatusOK)
		default:
			fg.Dash(0, 3, 7)
			p.StrokePath(&fg, 1.5, pal.TextMuted.Alpha(0.45))
		}
	})
}

// renderUsbWifiLinkCard visualizes ABPlayer's wired-pairing to Wi-Fi-streaming lifecycle:
// waiting for USB-C -> solid USB-C cable -> active sync data pulse -> cable splits & retracts
// as Wi-Fi wireless streaming blooms in the center.
func renderUsbWifiLinkCard(c *ui.Context, pal Palette, key string, connected, active, done bool, lanIP, peerIP, questTitle string) {
	animActive := animate(c, active)
	surfaceCard(c.Key(key), pal, 12, 16, 28).FillWidth().Children(func() {
		ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(18).Children(func() {
			// Left anchor: Desktop PC
			ui.Column(c).Width(86).AlignItems(ui.Center).Gap(4).Children(func() {
				ui.Image(c, svgComputerSolid).Size(46, 37)
				ui.Text(c, "电脑").FontSize(12).FontWeight(500).TextColor(pal.TextSecondary).SingleLine()
				if lanIP != "" {
					ui.Text(c, lanIP).FontSize(10.5).TextColor(pal.TextMuted).SingleLine()
				}
			})

			// Center animated USB-C <-> Wi-Fi transition stage
			stage := ui.Box(c.Key(key+"-stage")).Grow(1).Height(66).Center()
			joinT := clamp01(stage.AnimateTo("join", boolFloat(connected || active || done), springMorph))
			wifiT := clamp01(stage.AnimateTo("wifi", boolFloat(done), springMorph))
			phase := float32(0)
			if animActive {
				c.After(33 * time.Millisecond)
				phase = float32(math.Mod(float64(c.Now().UnixMilli())/1100.0, 1.0))
			}

			stage.Draw(func(p *ui.Painter, r ui.Rect) {
				cy := r.Y + r.H*0.56
				xL := r.X + 4
				xR := r.X + r.W - 4
				span := xR - xL
				if span < 20 {
					return
				}
				half := span / 2

				// Disconnected: short stubs (24%) -> Connected: full joined cable (100%) -> Wi-Fi: split & retract (22%)
				reach := 0.24 + (1.0-0.24)*joinT
				reach = reach + (0.22-reach)*wifiT
				segW := half * reach

				cableAlpha := 0.34 + (0.90-0.34)*joinT
				cableAlpha = cableAlpha + (0.14-cableAlpha)*wifiT
				cableCol := ui.RGB(44, 44, 46).Alpha(cableAlpha)

				// Subtle guide line in the open gap while waiting for USB-C
				if joinT < 0.92 && wifiT < 0.1 {
					gapAlpha := (1 - joinT) * 0.45
					var guide ui.Path
					guide.MoveTo(xL+segW+10, cy).LineTo(xR-segW-10, cy).Cap(ui.RoundCap).Dash(0, 4, 6)
					p.StrokePath(&guide, 1.5, pal.TextMuted.Alpha(gapAlpha))
				}

				// Left & right cable halves (seamless single stroke when fully joined)
				if joinT > 0.98 && wifiT < 0.02 {
					p.Fill(ui.Rect{X: xL, Y: cy - 2.5, W: span, H: 5}, cableCol, 2.5)
				} else {
					p.Fill(ui.Rect{X: xL, Y: cy - 2.5, W: segW, H: 5}, cableCol, 2.5)
					p.Fill(ui.Rect{X: xR - segW, Y: cy - 2.5, W: segW, H: 5}, cableCol, 2.5)
				}

				// Small USB-C plug tips when separated (before connecting or while retracting)
				if joinT < 0.92 && wifiT < 0.25 {
					tipAlpha := (1 - joinT) * (1 - wifiT*4) * 0.55
					if tipAlpha > 0.02 {
						tipCol := ui.RGB(44, 44, 46).Alpha(tipAlpha)
						p.Fill(ui.Rect{X: xL + segW - 3, Y: cy - 4.5, W: 9, H: 9}, tipCol, 2.5)
						p.Fill(ui.Rect{X: xR - segW - 6, Y: cy - 4.5, W: 9, H: 9}, tipCol, 2.5)
					}
				}

				// Active USB sync packet pulse streaming PC -> Quest
				if animActive && wifiT < 0.5 {
					pulseW := max(float32(36), span*0.24)
					px := xL + (span+pulseW)*phase - pulseW
					x0 := max(xL, px)
					x1 := min(xR, px+pulseW)
					if x1 > x0 {
						p.Fill(ui.Rect{X: x0, Y: cy - 4.5, W: x1 - x0, H: 9}, pal.Accent.Alpha(0.20), 4.5)
						p.Fill(ui.Rect{X: x0, Y: cy - 2.5, W: x1 - x0, H: 5}, pal.Accent, 2.5)
					}
				}

				// Soft wireless pill behind Wi-Fi badge once paired
				if wifiT > 0.05 {
					cx := (xL + xR) / 2
					haloW := min(float32(236), span*0.58)
					halo := ui.Rect{X: cx - haloW/2, Y: r.Y + 6, W: haloW, H: r.H - 12}
					p.Fill(halo, pal.Accent.Alpha(0.065*wifiT), 11)
					p.Stroke(halo, pal.Accent.Alpha(0.16*wifiT), 11, 1)
				}
			})

			stage.Children(func() {
				if done || wifiT > 0.45 {
					alpha := max(float32(0.15), wifiT)
					ui.Column(c).AlignItems(ui.Center).Gap(3).Children(func() {
						ui.Row(c).AlignItems(ui.Center).Gap(8).Children(func() {
							ui.Image(c, svgWifiBlue).Size(24, 19)
							ui.Text(c, "Wi-Fi 无线连接").FontSize(14).FontWeight(600).TextColor(pal.Accent.Alpha(alpha)).SingleLine()
						})
						wifiSub := "可拔掉数据线 · 局域网无线看片"
						if peerIP != "" {
							wifiSub = "局域网已连通 · 无需保持插线"
						}
						ui.Text(c, wifiSub).FontSize(11.5).TextColor(pal.TextSecondary.Alpha(alpha)).SingleLine()
					})
				} else {
					lbl := "USB-C 数据线 · 待连接"
					lblCol := pal.TextMuted
					if active {
						lbl = "正在通过 USB-C 同步连接信息…"
						lblCol = pal.Accent
					} else if connected {
						lbl = "USB-C 数据线"
						lblCol = pal.TextSecondary
					}
					ui.Column(c).Fill().AlignItems(ui.Center).Padding(4, 0, 0, 0).Children(func() {
						ui.Text(c, lbl).FontSize(12).FontWeight(500).TextColor(lblCol).SingleLine()
					})
				}
			})

			// Right anchor: Quest Headset
			qImg := svgHeadsetMuted
			qCol := pal.TextMuted
			if connected || done {
				qImg = svgHeadsetSolid
				qCol = pal.TextSecondary
			}
			ui.Column(c).Width(96).AlignItems(ui.Center).Gap(4).Children(func() {
				ui.Image(c, qImg).Size(46, 30)
				ui.Text(c, questTitle).FontSize(12).FontWeight(500).TextColor(qCol).SingleLine()
				if peerIP != "" {
					ui.Text(c, peerIP).FontSize(10.5).FontWeight(600).TextColor(pal.StatusOK).SingleLine()
				} else if done {
					ui.Text(c, "已配对").FontSize(10.5).FontWeight(600).TextColor(pal.StatusOK).SingleLine()
				} else if connected {
					ui.Text(c, "已连接").FontSize(10.5).TextColor(pal.StatusOK).SingleLine()
				}
			})
		})
	})
}

// drawQRMatrix paints a crisp scannable ISO/IEC 18004 QR code natively on GPU via ui.Painter.
func drawQRMatrix(c *ui.Context, key string, m *qrcode.Matrix, size float32) {
	ui.Box(c.Key(key)).Size(size, size).Radius(12).Background(ui.RGB(248, 250, 252)).Draw(func(p *ui.Painter, r ui.Rect) {
		if m == nil || m.Size <= 0 {
			return
		}
		quiet := 2
		cells := float32(m.Size + quiet*2)
		cell := min(r.W, r.H) / cells
		ox := r.X + (r.W-cell*cells)/2
		oy := r.Y + (r.H-cell*cells)/2
		dark := ui.RGB(18, 22, 28)
		for y := 0; y < m.Size; y++ {
			for x := 0; x < m.Size; x++ {
				if m.At(x, y) {
					rect := ui.Rect{
						X: ox + float32(x+quiet)*cell,
						Y: oy + float32(y+quiet)*cell,
						W: cell + 0.35,
						H: cell + 0.35,
					}
					p.Fill(rect, dark, 0)
				}
			}
		}
	})
}

func boolFloat(b bool) float32 {
	if b {
		return 1
	}
	return 0
}

func humanBytes(b int64) string {
	if b <= 0 {
		return "0 B"
	}
	const unit = 1024.0
	f := float64(b)
	switch {
	case f >= unit*unit*unit:
		return fmt.Sprintf("%.2f GB", f/(unit*unit*unit))
	case f >= unit*unit:
		return fmt.Sprintf("%.1f MB", f/(unit*unit))
	case f >= unit:
		return fmt.Sprintf("%.0f KB", f/unit)
	default:
		return fmt.Sprintf("%d B", b)
	}
}

func formatDurationSec(sec float64) string {
	if sec <= 0 {
		return "0:00"
	}
	total := int(sec + 0.5)
	m := total / 60
	s := total % 60
	if m >= 60 {
		return fmt.Sprintf("%d:%02d:%02d", m/60, m%60, s)
	}
	return fmt.Sprintf("%d:%02d", m, s)
}
