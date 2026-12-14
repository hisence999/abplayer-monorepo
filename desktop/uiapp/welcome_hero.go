package uiapp

import (
	"fmt"
	"math"
	"time"

	"github.com/egoist/mygo/ui"
)

const welcomeIntroDuration = 2.25

func (a *App) replayWelcomeIntro(now time.Time) {
	a.mu.Lock()
	a.onboard.welcomeStart = now
	a.mu.Unlock()
	a.invalidate()
}

func (a *App) setWelcomeHover(idx int) {
	a.mu.Lock()
	changed := a.onboard.welcomeHover != idx
	a.onboard.welcomeHover = idx
	a.mu.Unlock()
	if changed {
		a.invalidate()
	}
}

// renderWelcomeScreen renders the bespoke animated first-run welcome experience
// for obWelcome: a luminous GPU vector choreography (PC -> 2D/3D stereo prism ->
// Quest spatial theater with ambient relight), crisp brand typography, and 3
// interactive horizontal capability cards that dynamically spotlight the stage.
func (a *App) renderWelcomeScreen(c *ui.Context, pal Palette, v onboardView) {
	now := c.Now()
	a.mu.Lock()
	if a.onboard.welcomeStart.IsZero() {
		a.onboard.welcomeStart = now
	}
	start := a.onboard.welcomeStart
	hoverIdx := a.onboard.welcomeHover
	a.mu.Unlock()

	elapsed := now.Sub(start).Seconds()
	if elapsed < 0 {
		elapsed = 0
	}
	if animate(c, true) && elapsed < welcomeIntroDuration+0.15 {
		c.After(16 * time.Millisecond)
	}

	winW, winH := c.Size()
	panelW := min(float32(748), max(float32(640), winW-64))
	stageH := min(float32(236), max(float32(174), winH*0.36))

	ui.Column(c.Key("ob-welcome-body")).Grow(1).FillWidth().AlignItems(ui.Center).Padding(2, 24, 20, 24).Children(func() {
		ui.Column(c.Key("ob-welcome-panel")).Width(panelW).Grow(1).Gap(14).Children(func() {
			// Step indicator dots (kept in sync with the rest of onboarding).
			ui.Row(c.Key("ob-dots")).FillWidth().Justify(ui.Center).Gap(6).Children(func() {
				steps := obStepCount
				if (v.st.skipAvm || v.st.skipLibrary) && v.st.step < obReady {
					steps = obReady
				}
				for i := range steps {
					w, col := float32(6), pal.TrackBg
					if i == v.st.step {
						w, col = 18, pal.Accent
					} else if i < v.st.step {
						col = pal.Accent.Alpha(0.35)
					}
					ui.Box(c).Size(w, 6).Radius(3).Background(col)
				}
			})

			// Animated vector hero stage.
			a.renderWelcomeHeroStage(c, pal, stageH, start, hoverIdx)

			// Title & subtitle lockup (always legible & immediate, with silky subtle settle).
			titleP := easeOutCubic(timeWindow(elapsed, 0.15, 0.72))
			titleLift := (1 - titleP) * 6
			ui.Column(c.Key("ob-welcome-head")).
				FillWidth().
				AlignItems(ui.Center).
				Gap(6).
				Padding(4, 0, 2, 0).
				Transform(ui.Translation(0, titleLift)).
				Children(func() {
					ui.Text(c, "欢迎使用 ABPlayer").FontSize(23).FontWeight(700).TextColor(pal.TextPrimary)
					ui.Text(c, "把电脑上的视频、图片与 B 站，带进 Quest 沉浸空间影院").
						FontSize(13).TextColor(pal.TextSecondary).TextAlign(ui.Center)
				})

			// 3 interactive horizontal capability cards (hovering spotlights the hero stage).
			features := [...]struct {
				icon        *ui.SVG
				title, text string
				tag         string
				delay       float64
			}{
				{iconFolder, "PC 文件夹", "共享电脑视频与图片目录，头显按原层级局域网直连播放", "直连", 0.32},
				{iconModel, "实时 3D 转换", "头显端侧离线即开 3D，配合 NVIDIA 显卡享高精立体深度", "2D → 3D", 0.44},
				{iconQuest, "B 站与空间影院", "扫码同步 B 站，享边缘染光、双翼弹幕与无黑屏场景切换", "沉浸", 0.56},
			}

			hoveredNow := -1
			ui.Row(c.Key("ob-welcome-cards")).FillWidth().AlignItems(ui.Stretch).Gap(12).Children(func() {
				for i, f := range features {
					cardP := easeOutCubic(timeWindow(elapsed, f.delay, f.delay+0.52))
					cardLift := (1 - cardP) * 8

					card := ui.Column(c.Key(fmt.Sprintf("ob-feature-%d", i))).
						Grow(1).
						Basis(0).
						Radius(15).
						Padding(12, 13).
						Gap(6).
						Cursor(ui.CursorPointer).
						Transform(ui.Translation(0, cardLift))

					isHov := card.Hovered()
					if isHov {
						hoveredNow = i
					}
					hov := clamp01(card.AnimateTo("hov", boolFloat(isHov), hoverEase))

					card.Draw(func(p *ui.Painter, r ui.Rect) {
						bg := blendColor(pal.Card, ui.RGB(241, 247, 255), hov)
						border := blendColor(pal.CardBorder, pal.Accent.Alpha(0.45), hov)
						if hov > 0.02 {
							p.Shadow(r, 15, 0, 4, 14, 0, ui.RGBA(0, 113, 227, 0.09*hov))
						}
						p.Fill(r, bg, 15)
						p.Stroke(r, border, 15, 1)
					})

					card.Children(func() {
						ui.Row(c).FillWidth().AlignItems(ui.Center).Gap(8).Children(func() {
							ui.Box(c).Size(28, 28).Radius(9).Background(pal.AccentSoft).Center().Children(func() {
								ui.Icon(c, f.icon).Size(15, 15).TextColor(pal.Accent)
							})
							ui.Text(c, f.title).FontSize(13).FontWeight(600).TextColor(pal.TextPrimary).SingleLine().Grow(1)
							ui.Box(c).Padding(2, 7).Radius(99).Background(ui.RGBA(0, 113, 227, 0.08)).Children(func() {
								ui.Text(c, f.tag).FontSize(10).FontWeight(600).TextColor(pal.Accent).SingleLine()
							})
						})
						ui.Text(c, f.text).FontSize(11.5).TextColor(pal.TextSecondary)
					})
				}
			})
			if hoveredNow != hoverIdx {
				a.setWelcomeHover(hoveredNow)
			}

			ui.Spacer(c)

			// Clean footer with immediate non-blocking "开始" CTA.
			ui.Row(c.Key("ob-footer")).FillWidth().AlignItems(ui.Center).Gap(10).Children(func() {
				ui.Text(c, "约 1 分钟完成环境检查与头显配对，可随时在设置中重跑引导").
					FontSize(11.5).TextColor(pal.TextMuted)
				ui.Spacer(c)
				if largePillButton(c, "ob-primary", pal, "开始", true, false) {
					a.goOnboard(obPrepare)
				}
			})
		})
	})
}

func (a *App) renderWelcomeHeroStage(c *ui.Context, pal Palette, height float32, start time.Time, hoverIdx int) {
	live := animate(c, true)

	stage := ui.Box(c.Key("ob-welcome-stage")).
		FillWidth().
		Height(height).
		Radius(22)

	h0 := clamp01(stage.AnimateTo("wh0", boolFloat(hoverIdx == 0), springPill))
	h1 := clamp01(stage.AnimateTo("wh1", boolFloat(hoverIdx == 1), springPill))
	h2 := clamp01(stage.AnimateTo("wh2", boolFloat(hoverIdx == 2), springPill))

	stage.Draw(func(p *ui.Painter, r ui.Rect) {
		t := p.Now().Sub(start).Seconds()
		if t < 0 {
			t = 0
		}
		if live {
			if t < welcomeIntroDuration+0.25 {
				p.AnimationFrameRate(60)
			} else {
				p.AnimationFrameRate(30)
			}
		}

		// Soft luminous pearl-ice stage backdrop.
		p.FillGradient(r, ui.LinearGradient{
			Angle: 180,
			Oklab: true,
			Stops: []ui.GradientStop{
				{Color: ui.RGB(255, 255, 255), At: 0},
				{Color: ui.RGB(245, 250, 255), At: 0.58},
				{Color: ui.RGB(236, 245, 255), At: 1},
			},
		}, 22)

		p.Clip(r, 22, func() {
			drawWelcomeStageArtwork(p, r, t, h0, h1, h2)
		})

		// Crisp inner specular rim + hairline border.
		p.Stroke(ui.Rect{X: r.X + 1, Y: r.Y + 1, W: r.W - 2, H: r.H - 2}, ui.RGBA(255, 255, 255, 0.9), 21, 1.5)
		p.Stroke(r, ui.RGBA(186, 214, 248, 0.65), 22, 1)
	})

	// Native DPI-crisp node labels + subtle top-right replay button.
	stage.Children(func() {
		// Subtle top-right replay icon button.
		replayBtn := ui.ButtonBase(c.Key("ob-welcome-replay")).
			Absolute().Top(10).Right(10).
			Size(26, 26).Radius(13).Center().
			Cursor(ui.CursorPointer).
			Label("重播动画").
			Tooltip("重播开屏动画")
		rh := clamp01(replayBtn.AnimateTo("hov", boolFloat(replayBtn.Hovered()), hoverEase))
		replayBtn.Draw(func(p *ui.Painter, r ui.Rect) {
			p.Fill(r, ui.RGBA(255, 255, 255, 0.65+0.30*rh), 13)
			p.Stroke(r, ui.RGBA(175, 206, 245, 0.45+0.35*rh), 13, 1)
		})
		replayBtn.Children(func() {
			ic := pal.TextMuted
			if replayBtn.Hovered() {
				ic = pal.Accent
			}
			ui.Icon(c, iconRefresh).Size(12.5, 12.5).TextColor(ic)
		})
		if replayBtn.Clicked() {
			a.replayWelcomeIntro(c.Now())
		}

		// Clean bottom triad node captions aligned to the 3 hero columns.
		labelColor := func(idx int, base ui.Color) ui.Color {
			if hoverIdx == idx {
				return pal.Accent
			}
			return base
		}
		ui.Row(c.Key("ob-stage-labels")).
			Absolute().Left(0).Right(0).Bottom(11).
			AlignItems(ui.Center).
			IgnoreInput(true).
			Children(func() {
				labels := [3]struct {
					text   string
					weight int
				}{
					{"PC 共享与算力", 500},
					{"2D → 3D 立体深度", 600},
					{"Quest 空间影院", 500},
				}
				for i, lb := range labels {
					w := lb.weight
					if hoverIdx == i {
						w = 600
					}
					ui.Row(c).Grow(1).Basis(0).Justify(ui.Center).Children(func() {
						ui.Text(c, lb.text).FontSize(11).FontWeight(w).TextColor(labelColor(i, pal.TextSecondary)).SingleLine()
					})
				}
			})
	})
}

func drawWelcomeStageArtwork(p *ui.Painter, r ui.Rect, t float64, h0, h1, h2 float32) {
	s := min(r.W/680.0, r.H/220.0)
	cy := r.Y + r.H*0.445
	pcX := r.X + r.W*(1.0/6.0)
	midX := r.X + r.W*0.500
	questX := r.X + r.W*(5.0/6.0)

	// Opening choreography progress curves (graceful presence even at t=0).
	pcIn := easeOutBack(timeWindow(t, 0.00, 0.56))
	bridgeLIn := easeOutCubic(timeWindow(t, 0.28, 0.88))
	midIn := easeOutBack(timeWindow(t, 0.42, 0.98))
	splitIn := easeOutCubic(timeWindow(t, 0.78, 1.56))
	bridgeRIn := easeOutCubic(timeWindow(t, 0.62, 1.20))
	questIn := easeOutBack(timeWindow(t, 0.72, 1.32))
	relightIn := easeOutCubic(timeWindow(t, 1.05, 1.85))
	scanP := easeInOutCubic(timeWindow(t, 0.12, 1.38))

	// Gentle ambient breathing phase after opening.
	breath := float32(math.Sin(t * 1.65))
	floatY := breath * 2.4 * s

	// 1. Ambient spatial radial light fields (responsive to hover).
	p.FillRadialGradient(r, ui.RadialGradient{
		Center: ui.Point{X: 0.17, Y: 0.44},
		Radius: r.W * (0.24 + 0.05*h0),
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(56, 189, 248, 0.12+0.12*h0), At: 0},
			{Color: ui.RGBA(56, 189, 248, 0), At: 1},
		},
	}, 0)
	p.FillRadialGradient(r, ui.RadialGradient{
		Center: ui.Point{X: 0.50, Y: 0.44},
		Radius: r.W * (0.28 + 0.06*h1),
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(0, 113, 227, (0.09+0.11*h1)*float32(0.35+0.65*splitIn)), At: 0},
			{Color: ui.RGBA(56, 189, 248, (0.05+0.06*h1)*float32(0.35+0.65*splitIn)), At: 0.55},
			{Color: ui.RGBA(56, 189, 248, 0), At: 1},
		},
	}, 0)
	// Quest immersive ambient relight aura (cool cyan + serene violet-blue tint).
	relightAlpha := float32(0.20+0.80*relightIn) * (1 + 0.45*h2)
	p.FillRadialGradient(r, ui.RadialGradient{
		Center: ui.Point{X: 0.80, Y: 0.40},
		Radius: r.W * (0.24 + 0.05*h2),
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(56, 189, 248, min(0.28, 0.14*relightAlpha)), At: 0},
			{Color: ui.RGBA(56, 189, 248, 0), At: 1},
		},
	}, 0)
	p.FillRadialGradient(r, ui.RadialGradient{
		Center: ui.Point{X: 0.88, Y: 0.52},
		Radius: r.W * (0.20 + 0.05*h2),
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(99, 102, 241, min(0.22, 0.10*relightAlpha)), At: 0},
			{Color: ui.RGBA(99, 102, 241, 0), At: 1},
		},
	}, 0)

	// 2. Subtle curved holographic horizon arcs (homage to ABPlayer's seamless holo-grid transition).
	for i := 0; i < 4; i++ {
		frac := float32(i) / 3.0
		arcY := r.Y + r.H*(0.70+frac*0.11)
		curveLift := (10 + frac*14) * s
		var arc ui.Path
		arc.MoveTo(r.X+28*s, arcY+curveLift).
			QuadTo(r.X+r.W*0.5, arcY-curveLift*0.7, r.X+r.W-28*s, arcY+curveLift)
		p.StrokePath(&arc, 1.0, ui.RGBA(56, 189, 248, 0.075+(1-frac)*0.055))
	}

	// Opening holographic sweep wave (0.12s -> 1.38s).
	if scanP > 0.001 && scanP < 0.999 {
		fade := float32(math.Sin(float64(scanP) * math.Pi))
		sx := r.X - 30*s + (r.W+60*s)*scanP
		var sweep ui.Path
		sweep.MoveTo(sx-12*s, r.Y+12*s).
			QuadTo(sx+18*s, r.Y+r.H*0.5, sx-12*s, r.Y+r.H-12*s)
		p.StrokePathGradient(&sweep, 3.0*s, ui.LinearGradient{
			Angle: 180,
			Stops: []ui.GradientStop{
				{Color: ui.RGBA(56, 189, 248, 0), At: 0},
				{Color: ui.RGBA(56, 189, 248, 0.55*fade), At: 0.5},
				{Color: ui.RGBA(0, 113, 227, 0), At: 1},
			},
		})
	}

	// 3. Curved optical data bridges connecting PC -> 2D/3D Core -> Quest.
	leftStart := ui.Point{X: pcX + 58*s, Y: cy}
	leftEnd := ui.Point{X: midX - 62*s, Y: cy}
	rightStart := ui.Point{X: midX + 62*s, Y: cy}
	rightEnd := ui.Point{X: questX - 68*s, Y: cy}

	drawOpticalBridge(p, leftStart, leftEnd, -14*s, bridgeLIn, t, s, 0.95+0.45*h0+0.25*h1, h0)
	drawOpticalBridge(p, rightStart, rightEnd, 14*s, bridgeRIn, t+0.45, s, 0.95+0.35*h1+0.45*h2, max(h1, h2))

	// 4. Left Node: PC Desktop Companion.
	pcScale := 0.88 + 0.12*pcIn
	pcLiftY := -3.5*s*h0 + floatY*0.45
	p.Transform(ui.Scaling(pcScale, pcScale), pcX, cy, func() {
		drawPCNode(p, pcX, cy+pcLiftY, s, h0, t)
	})

	// 5. Center Focal Sculpture: 2D -> 3D Stereo Parallax Prism Transformation.
	midScale := 0.86 + 0.14*midIn
	midLiftY := -4.0*s*h1 - floatY*0.65
	splitFactor := 0.18 + 0.82*splitIn + 0.34*h1 + 0.04*breath
	p.Transform(ui.Scaling(midScale, midScale), midX, cy, func() {
		drawStereoCoreNode(p, midX, cy+midLiftY, s, splitFactor, h1, t)
	})

	// 6. Right Node: Meta Quest Spatial Visor + Immersive Relight + Twin-Wing Danmaku.
	questScale := 0.88 + 0.12*questIn
	questLiftY := -3.5*s*h2 + floatY*0.55
	p.Transform(ui.Scaling(questScale, questScale), questX, cy, func() {
		drawQuestTheaterNode(p, questX, cy+questLiftY, s, relightIn, h2, t)
	})
}

func drawOpticalBridge(p *ui.Painter, a, b ui.Point, bowY, reveal float32, t float64, s, speed, boost float32) {
	c1 := ui.Point{X: a.X + (b.X-a.X)*0.34, Y: a.Y + bowY}
	c2 := ui.Point{X: a.X + (b.X-a.X)*0.66, Y: b.Y - bowY*0.45}

	var track ui.Path
	track.MoveTo(a.X, a.Y).CubeTo(c1.X, c1.Y, c2.X, c2.Y, b.X, b.Y).Cap(ui.RoundCap)
	p.StrokePath(&track, 1.6*s, ui.RGBA(147, 197, 253, 0.35))

	trimEnd := max(float32(0.08), clamp01(reveal))
	var active ui.Path
	active.MoveTo(a.X, a.Y).CubeTo(c1.X, c1.Y, c2.X, c2.Y, b.X, b.Y).Cap(ui.RoundCap).Trim(0, trimEnd)
	p.StrokePathGradient(&active, (2.2+0.6*boost)*s, ui.LinearGradient{
		Angle: 90,
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(56, 189, 248, 0.65+0.25*boost), At: 0},
			{Color: ui.RGBA(0, 113, 227, 0.85+0.15*boost), At: 1},
		},
	})

	// Traveling luminous stream beads along the cubic Bezier curve.
	if trimEnd > 0.35 {
		for k := 0; k < 2; k++ {
			u := float32(math.Mod(t*float64(0.42*speed)+float64(k)*0.5, 1.0))
			if u > trimEnd {
				continue
			}
			pt := cubicPoint(a, c1, c2, b, u)
			edgeFade := float32(math.Sin(float64(u/trimEnd) * math.Pi))
			haloR := (7.0 + 2.0*boost) * s
			p.Fill(ui.Rect{X: pt.X - haloR, Y: pt.Y - haloR, W: haloR * 2, H: haloR * 2}, ui.RGBA(56, 189, 248, 0.24*edgeFade), haloR)
			coreR := 2.7 * s
			p.Fill(ui.Rect{X: pt.X - coreR, Y: pt.Y - coreR, W: coreR * 2, H: coreR * 2}, ui.RGBA(0, 113, 227, 0.92*edgeFade), coreR)
		}
	}
}

func drawPCNode(p *ui.Painter, cx, cy, s, hover float32, t float64) {
	w, h := 104*s, 68*s
	box := ui.Rect{X: cx - w/2, Y: cy - h/2 - 6*s, W: w, H: h}
	rad := 14 * s

	p.Shadow(box, rad, 0, (6+2*hover)*s, (16+4*hover)*s, 0, ui.RGBA(0, 82, 184, 0.10+0.07*hover))
	p.FillGradient(box, ui.LinearGradient{
		Angle: 180,
		Stops: []ui.GradientStop{
			{Color: ui.RGB(255, 255, 255), At: 0},
			{Color: ui.RGB(242, 248, 255), At: 1},
		},
	}, rad)
	rim := blendColor(ui.RGB(178, 212, 250), ui.RGB(0, 113, 227), 0.25+0.65*hover)
	p.Stroke(box, rim, rad, (1.6+0.4*hover)*s)

	// Minimal studio monitor neck & base bar.
	p.Fill(ui.Rect{X: cx - 7*s, Y: box.Y + box.H, W: 14 * s, H: 6.5 * s}, ui.RGB(182, 214, 250), 2.5*s)
	p.FillGradient(ui.Rect{X: cx - 24*s, Y: box.Y + box.H + 6.5*s, W: 48 * s, H: 5 * s}, ui.LinearGradient{
		Angle: 90,
		Stops: []ui.GradientStop{
			{Color: ui.RGB(158, 202, 252), At: 0},
			{Color: ui.RGB(59, 143, 246), At: 0.5},
			{Color: ui.RGB(158, 202, 252), At: 1},
		},
	}, 2.5*s)

	// Mini video & photo folder tiles inside the monitor.
	pad := 10 * s
	mainTile := ui.Rect{X: box.X + pad, Y: box.Y + pad, W: 48 * s, H: h - 2*pad}
	p.FillGradient(mainTile, ui.LinearGradient{
		Angle: 145,
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(56, 189, 248, 0.22+0.12*hover), At: 0},
			{Color: ui.RGBA(0, 113, 227, 0.16+0.12*hover), At: 1},
		},
	}, 8*s)
	// Tiny crisp 2D play icon inside main tile.
	drawRoundedPlayPrism(p, mainTile.X+mainTile.W*0.52, mainTile.Y+mainTile.H*0.50, 9.5*s, ui.LinearGradient{
		Angle: 135,
		From:  ui.RGB(56, 168, 255),
		To:    ui.RGB(0, 113, 227),
	}, 0.92)

	// Two miniature stacked media/photo cards on right half of screen.
	pulse := float32(0.5 + 0.5*math.Sin(t*2.4))
	sideX := mainTile.X + mainTile.W + 6*s
	sideW := box.X + box.W - pad - sideX
	halfH := (mainTile.H - 5*s) / 2
	p.Fill(ui.Rect{X: sideX, Y: mainTile.Y, W: sideW, H: halfH}, ui.RGBA(0, 113, 227, 0.10+0.07*pulse+0.08*hover), 5*s)
	p.Fill(ui.Rect{X: sideX, Y: mainTile.Y + halfH + 5*s, W: sideW, H: halfH}, ui.RGBA(56, 189, 248, 0.16+0.06*(1-pulse)+0.08*hover), 5*s)
}

func drawStereoCoreNode(p *ui.Painter, cx, cy, s, split, hover float32, t float64) {
	// Rotating subtle dashed depth orbit behind the split prism.
	orbitR := (50 + 5*hover) * s
	var orbit ui.Path
	orbit.Circle(cx, cy, orbitR).Cap(ui.RoundCap).Dash(float32(math.Mod(t*18.0, 200.0)), 6*s, 9*s)
	p.StrokePath(&orbit, (1.3+0.5*hover)*s, ui.RGBA(56, 189, 248, 0.30+0.34*hover))

	// Split offset along stereo parallax axis.
	dx := 13.5 * s * split
	dy := 3.0 * s * split
	cardW, cardH := 64*s, 64*s
	rad := 17 * s

	backRect := ui.Rect{X: cx - cardW/2 - dx, Y: cy - cardH/2 - dy, W: cardW, H: cardH}
	frontRect := ui.Rect{X: cx - cardW/2 + dx, Y: cy - cardH/2 + dy, W: cardW, H: cardH}

	// Subtle stereo parallax connector threads linking back plane to front plane.
	if split > 0.2 {
		threadCol := ui.RGBA(56, 189, 248, min(0.55, 0.32*split+0.20*hover))
		for _, pt := range [][4]float32{
			{backRect.X + 12*s, backRect.Y + 6*s, frontRect.X + 12*s, frontRect.Y + 6*s},
			{backRect.X + backRect.W - 12*s, backRect.Y + backRect.H - 6*s, frontRect.X + frontRect.W - 12*s, frontRect.Y + frontRect.H - 6*s},
		} {
			var ray ui.Path
			ray.MoveTo(pt[0], pt[1]).LineTo(pt[2], pt[3]).Dash(0, 3*s, 4*s).Cap(ui.RoundCap)
			p.StrokePath(&ray, 1.2*s, threadCol)
		}
	}

	// Back left-eye stereo depth glass plane (translucent cyan).
	p.FillGradient(backRect, ui.LinearGradient{
		Angle: 135,
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(103, 232, 249, 0.30+0.12*hover), At: 0},
			{Color: ui.RGBA(56, 189, 248, 0.20+0.10*hover), At: 1},
		},
	}, rad)
	p.Stroke(backRect, ui.RGBA(34, 197, 246, 0.56+0.24*hover), rad, 1.4*s)
	drawRoundedPlayPrism(p, backRect.X+backRect.W*0.53, backRect.Y+backRect.H*0.50, 15.5*s, ui.LinearGradient{
		Angle: 135,
		From:  ui.RGB(103, 232, 249),
		To:    ui.RGB(56, 189, 248),
	}, 0.58)

	// Front right-eye hero glass plane (luminous frosted white + Apple blue prism).
	p.Shadow(frontRect, rad, 0, (8+3*hover)*s, (20+6*hover)*s, 0, ui.RGBA(0, 90, 200, 0.14+0.08*hover))
	p.FillGradient(frontRect, ui.LinearGradient{
		Angle: 165,
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(255, 255, 255, 0.96), At: 0},
			{Color: ui.RGBA(240, 248, 255, 0.92), At: 1},
		},
	}, rad)
	frontRim := blendColor(ui.RGB(152, 200, 252), ui.RGB(0, 113, 227), 0.35+0.60*hover)
	p.Stroke(frontRect, frontRim, rad, (1.6+0.5*hover)*s)
	drawRoundedPlayPrism(p, frontRect.X+frontRect.W*0.53, frontRect.Y+frontRect.H*0.50, 16.5*s, ui.LinearGradient{
		Angle: 135,
		Stops: []ui.GradientStop{
			{Color: ui.RGB(59, 160, 255), At: 0},
			{Color: ui.RGB(0, 113, 227), At: 0.55},
			{Color: ui.RGB(0, 82, 184), At: 1},
		},
	}, 0.96)
}

func drawQuestTheaterNode(p *ui.Painter, cx, cy, s, relight, hover float32, t float64) {
	// Outer curved ambient light wings (relight + curved cinema FOV).
	wingAlpha := (0.22 + 0.34*relight + 0.28*hover) * float32(0.88+0.12*math.Sin(t*2.0))
	var leftWing, rightWing ui.Path
	leftWing.MoveTo(cx-62*s, cy-19*s).QuadTo(cx-71*s, cy, cx-62*s, cy+19*s).Cap(ui.RoundCap)
	rightWing.MoveTo(cx+62*s, cy-19*s).QuadTo(cx+71*s, cy, cx+62*s, cy+19*s).Cap(ui.RoundCap)
	p.StrokePath(&leftWing, 2.8*s, ui.RGBA(56, 189, 248, wingAlpha))
	p.StrokePath(&rightWing, 2.8*s, ui.RGBA(99, 102, 241, wingAlpha*0.85))

	// Subtle twin-wing danmaku micro-streaks floating cleanly outside the curved wings.
	if relight > 0.2 {
		dmAlpha := (0.28 + 0.36*hover) * relight
		for i := 0; i < 2; i++ {
			phase := float32(math.Mod(t*0.24+float64(i)*0.5, 1.0))
			fade := float32(math.Sin(float64(phase) * math.Pi))
			dy := (14 - phase*28) * s
			// Left outer wing danmaku pill (clear of left curved wing)
			p.Fill(ui.Rect{X: cx - 86*s, Y: cy + dy, W: (10 + float32(i)*3) * s, H: 2.5 * s}, ui.RGBA(56, 189, 248, dmAlpha*fade), 1.25*s)
			// Right outer wing danmaku pill (clear of right curved wing)
			p.Fill(ui.Rect{X: cx + 75*s, Y: cy - dy*0.85, W: (12 - float32(i)*3) * s, H: 2.5 * s}, ui.RGBA(0, 113, 227, dmAlpha*0.85*fade), 1.25*s)
		}
	}

	// Sculpted Quest visor silhouette matching our APK icon geometry.
	visorShadow := buildVisorPath(cx, cy+5*s, 114*s, 72*s)
	p.FillPath(&visorShadow, ui.RGBA(0, 82, 184, 0.08+0.05*hover))

	visor := buildVisorPath(cx, cy, 114*s, 72*s)
	p.FillPathGradient(&visor, ui.LinearGradient{
		Angle: 180,
		Stops: []ui.GradientStop{
			{Color: ui.RGB(255, 255, 255), At: 0},
			{Color: ui.RGB(242, 249, 255), At: 0.72},
			{Color: ui.RGB(231, 243, 255), At: 1},
		},
	})
	visorRim := blendColor(ui.RGB(158, 202, 250), ui.RGB(0, 113, 227), 0.30+0.62*hover)
	p.StrokePath(&visor, (1.8+0.5*hover)*s, visorRim)

	// Inner curved spatial theater screen glow + stereo prism emblem.
	inner := ui.Rect{X: cx - 36*s, Y: cy - 20*s, W: 72 * s, H: 38 * s}
	p.FillGradient(inner, ui.LinearGradient{
		Angle: 120,
		Stops: []ui.GradientStop{
			{Color: ui.RGBA(56, 189, 248, 0.16+0.14*hover), At: 0},
			{Color: ui.RGBA(0, 113, 227, 0.12+0.12*hover), At: 0.6},
			{Color: ui.RGBA(99, 102, 241, 0.12+0.12*hover), At: 1},
		},
	}, 10*s)
	drawRoundedPlayPrism(p, cx-3.5*s, cy-2*s, 10.5*s, ui.LinearGradient{
		Angle: 135,
		From:  ui.RGB(103, 232, 249),
		To:    ui.RGB(56, 189, 248),
	}, 0.50)
	drawRoundedPlayPrism(p, cx+3.5*s, cy, 11.2*s, ui.LinearGradient{
		Angle: 135,
		From:  ui.RGB(59, 160, 255),
		To:    ui.RGB(0, 113, 227),
	}, 0.95)
}

func buildVisorPath(cx, cy, w, h float32) ui.Path {
	hw, hh := w/2, h/2
	var path ui.Path
	path.MoveTo(cx-hw*0.60, cy-hh*0.92).
		CubeTo(cx-hw*0.22, cy-hh*1.02, cx+hw*0.22, cy-hh*1.02, cx+hw*0.60, cy-hh*0.92).
		CubeTo(cx+hw*0.86, cy-hh*0.84, cx+hw, cy-hh*0.54, cx+hw, cy-hh*0.10).
		LineTo(cx+hw, cy+hh*0.22).
		CubeTo(cx+hw, cy+hh*0.66, cx+hw*0.80, cy+hh*0.96, cx+hw*0.52, cy+hh*0.98).
		LineTo(cx+hw*0.32, cy+hh*0.98).
		CubeTo(cx+hw*0.20, cy+hh*0.98, cx+hw*0.14, cy+hh*0.86, cx+hw*0.09, cy+hh*0.76).
		CubeTo(cx+hw*0.04, cy+hh*0.66, cx-hw*0.04, cy+hh*0.66, cx-hw*0.09, cy+hh*0.76).
		CubeTo(cx-hw*0.14, cy+hh*0.86, cx-hw*0.20, cy+hh*0.98, cx-hw*0.32, cy+hh*0.98).
		LineTo(cx-hw*0.52, cy+hh*0.98).
		CubeTo(cx-hw*0.80, cy+hh*0.96, cx-hw, cy+hh*0.66, cx-hw, cy+hh*0.22).
		LineTo(cx-hw, cy-hh*0.10).
		CubeTo(cx-hw, cy-hh*0.54, cx-hw*0.86, cy-hh*0.84, cx-hw*0.60, cy-hh*0.92).
		Close()
	return path
}

func drawRoundedPlayPrism(p *ui.Painter, cx, cy, r float32, grad ui.LinearGradient, alpha float32) {
	// Equilateral rounded play triangle centered visually around (cx, cy).
	xL := cx - r*0.72
	xR := cx + r*0.96
	yT := cy - r*0.94
	yB := cy + r*0.94
	c := r * 0.24

	var tri ui.Path
	tri.MoveTo(xL, yT+c).
		QuadTo(xL, yT-c*0.25, xL+c*1.25, yT+c*0.38).
		LineTo(xR-c*0.9, cy-c*0.52).
		QuadTo(xR+c*0.35, cy, xR-c*0.9, cy+c*0.52).
		LineTo(xL+c*1.25, yB-c*0.38).
		QuadTo(xL, yB+c*0.25, xL, yB-c).
		Close()

	if len(grad.Stops) > 0 {
		stops := make([]ui.GradientStop, len(grad.Stops))
		for i, st := range grad.Stops {
			stops[i] = ui.GradientStop{Color: st.Color.Alpha(float32(st.Color.A) / 255.0 * alpha), At: st.At}
		}
		grad.Stops = stops
	} else {
		grad.From = grad.From.Alpha(float32(grad.From.A) / 255.0 * alpha)
		grad.To = grad.To.Alpha(float32(grad.To.A) / 255.0 * alpha)
	}
	p.FillPathGradient(&tri, grad)
}

func cubicPoint(p0, p1, p2, p3 ui.Point, t float32) ui.Point {
	u := 1 - t
	tt, uu := t*t, u*u
	uuu, ttt := uu*u, tt*t
	return ui.Point{
		X: uuu*p0.X + 3*uu*t*p1.X + 3*u*tt*p2.X + ttt*p3.X,
		Y: uuu*p0.Y + 3*uu*t*p1.Y + 3*u*tt*p2.Y + ttt*p3.Y,
	}
}

func timeWindow(elapsed, start, end float64) float32 {
	if end <= start {
		return 1
	}
	return clamp01(float32((elapsed - start) / (end - start)))
}

func easeOutCubic(t float32) float32 {
	u := 1 - clamp01(t)
	return 1 - u*u*u
}

func easeInOutCubic(t float32) float32 {
	t = clamp01(t)
	if t < 0.5 {
		return 4 * t * t * t
	}
	u := -2*t + 2
	return 1 - u*u*u/2
}

func easeOutBack(t float32) float32 {
	t = clamp01(t)
	const c1 = 1.35
	const c3 = c1 + 1
	u := t - 1
	return 1 + c3*u*u*u + c1*u*u
}

func blendColor(a, b ui.Color, t float32) ui.Color {
	t = clamp01(t)
	lerp := func(x, y uint8) uint8 {
		return uint8(float32(x) + (float32(y)-float32(x))*t + 0.5)
	}
	return ui.Color{
		R: lerp(a.R, b.R),
		G: lerp(a.G, b.G),
		B: lerp(a.B, b.B),
		A: lerp(a.A, b.A),
	}
}
