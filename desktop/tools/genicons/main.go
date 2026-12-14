// Command genicons renders canonical vector icons from ../assets/icons/*.svg
// into Go desktop embedded assets, Windows .ico / .syso resources, and Unity
// Quest APK icon PNGs.
package main

import (
	"bytes"
	"encoding/binary"
	"flag"
	"fmt"
	"image"
	"image/color"
	"image/png"
	"os"
	"path/filepath"
	"slices"
	"unicode/utf16"

	"github.com/egoist/mygo/ui"
)

var windowsIconSizes = []int{16, 24, 32, 48, 64, 128, 256}

func main() {
	previewPath := flag.String("preview", "", "optional path to write a side-by-side icon inspection sheet PNG")
	flag.Parse()

	if err := run(*previewPath); err != nil {
		fmt.Fprintf(os.Stderr, "genicons: %v\n", err)
		os.Exit(1)
	}
}

func run(previewPath string) error {
	srcDir := filepath.Join("..", "assets", "icons")
	deskSVGBytes, err := os.ReadFile(filepath.Join(srcDir, "abplayer-desktop.svg"))
	if err != nil {
		return err
	}
	apkSVGBytes, err := os.ReadFile(filepath.Join(srcDir, "abplayer-apk.svg"))
	if err != nil {
		return err
	}
	bgSVGBytes, err := os.ReadFile(filepath.Join(srcDir, "abplayer-apk-adaptive-bg.svg"))
	if err != nil {
		return err
	}
	fgSVGBytes, err := os.ReadFile(filepath.Join(srcDir, "abplayer-apk-adaptive-fg.svg"))
	if err != nil {
		return err
	}
	bannerSVGBytes, err := os.ReadFile(filepath.Join(srcDir, "abplayer-apk-banner.svg"))
	if err != nil {
		return err
	}

	deskSVG, err := ui.ParseSVG(deskSVGBytes)
	if err != nil {
		return fmt.Errorf("parse desktop svg: %w", err)
	}
	apkSVG, err := ui.ParseSVG(apkSVGBytes)
	if err != nil {
		return fmt.Errorf("parse apk svg: %w", err)
	}
	bgSVG, err := ui.ParseSVG(bgSVGBytes)
	if err != nil {
		return fmt.Errorf("parse adaptive bg svg: %w", err)
	}
	fgSVG, err := ui.ParseSVG(fgSVGBytes)
	if err != nil {
		return fmt.Errorf("parse adaptive fg svg: %w", err)
	}
	bannerSVG, err := ui.ParseSVG(bannerSVGBytes)
	if err != nil {
		return fmt.Errorf("parse apk banner svg: %w", err)
	}

	// Copy canonical SVGs into uiapp/assets for //go:embed.
	uiAssets := filepath.Join("uiapp", "assets")
	if err := os.MkdirAll(uiAssets, 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(uiAssets, "abplayer-desktop.svg"), deskSVGBytes, 0o644); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(uiAssets, "abplayer-apk.svg"), apkSVGBytes, 0o644); err != nil {
		return err
	}

	// Supersample desktop icon at 1024x1024 and area-downsample cleanly to every Windows size.
	deskHi := deskSVG.Image(1024, 1024, nil)
	desk256 := encodePNG(resizeArea(deskHi, 256))
	if err := os.WriteFile(filepath.Join(uiAssets, "abplayer-desktop.png"), desk256, 0o644); err != nil {
		return err
	}

	winPNGs := make([][]byte, len(windowsIconSizes))
	for i, sz := range windowsIconSizes {
		winPNGs[i] = encodePNG(resizeArea(deskHi, sz))
	}

	deskAssets := filepath.Join("assets")
	if err := os.MkdirAll(deskAssets, 0o755); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(deskAssets, "abplayer-desktop.ico"), buildICO(winPNGs), 0o644); err != nil {
		return err
	}

	syso, err := buildWinResSyso("amd64", winPNGs)
	if err != nil {
		return err
	}
	if err := os.WriteFile("resource_windows_amd64.syso", syso, 0o644); err != nil {
		return err
	}

	// Export Unity Quest APK icons (512px main/legacy/round + 432px adaptive pair + 1280x720 wide launcher banner).
	unityDir := filepath.Join("..", "quest-apk", "Assets", "ABPlayer", "Branding")
	if err := os.MkdirAll(unityDir, 0o755); err != nil {
		return err
	}
	apkHi := apkSVG.Image(1024, 1024, nil)
	bgHi := bgSVG.Image(864, 864, nil)
	fgHi := fgSVG.Image(864, 864, nil)
	bannerHi := bannerSVG.Image(2560, 1440, nil)
	if err := os.WriteFile(filepath.Join(unityDir, "ABPlayerIcon.png"), encodePNG(resizeAreaRect(apkHi, 512, 512)), 0o644); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(unityDir, "ABPlayerIconAdaptiveBg.png"), encodePNG(resizeAreaRect(bgHi, 432, 432)), 0o644); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(unityDir, "ABPlayerIconAdaptiveFg.png"), encodePNG(resizeAreaRect(fgHi, 432, 432)), 0o644); err != nil {
		return err
	}
	if err := os.WriteFile(filepath.Join(unityDir, "ABPlayerBanner.png"), encodePNG(resizeAreaRect(bannerHi, 1280, 720)), 0o644); err != nil {
		return err
	}

	if previewPath != "" {
		sheet := buildPreviewSheet(apkHi, deskHi, bgHi, fgHi)
		if err := os.MkdirAll(filepath.Dir(previewPath), 0o755); err != nil {
			return err
		}
		if err := os.WriteFile(previewPath, encodePNG(sheet), 0o644); err != nil {
			return err
		}
	}

	fmt.Println("Generated desktop SVG/PNG/ICO/SYSO and Unity Quest APK branding PNGs.")
	return nil
}

func encodePNG(img image.Image) []byte {
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		panic(err)
	}
	return buf.Bytes()
}

// resizeArea scales img down cleanly to a square with premultiplied area averaging.
func resizeArea(img image.Image, size int) *image.NRGBA {
	return resizeAreaRect(img, size, size)
}

// resizeAreaRect scales img down cleanly to dstW x dstH with premultiplied area averaging.
func resizeAreaRect(img image.Image, dstW, dstH int) *image.NRGBA {
	b := img.Bounds()
	w, h := b.Dx(), b.Dy()
	dst := image.NewNRGBA(image.Rect(0, 0, dstW, dstH))
	if w <= 0 || h <= 0 {
		return dst
	}
	sx, sy := float64(w)/float64(dstW), float64(h)/float64(dstH)
	at := func(x, y int) (float64, float64, float64, float64) {
		c := color.NRGBAModel.Convert(img.At(b.Min.X+min(max(x, 0), w-1), b.Min.Y+min(max(y, 0), h-1))).(color.NRGBA)
		a := float64(c.A)
		return float64(c.R) * a, float64(c.G) * a, float64(c.B) * a, a
	}
	for y := range dstH {
		for x := range dstW {
			var r, g, bl, a, n float64
			x0, x1 := int(float64(x)*sx), max(int(float64(x+1)*sx), int(float64(x)*sx)+1)
			y0, y1 := int(float64(y)*sy), max(int(float64(y+1)*sy), int(float64(y)*sy)+1)
			for yy := y0; yy < y1; yy++ {
				for xx := x0; xx < x1; xx++ {
					cr, cg, cb, ca := at(xx, yy)
					r, g, bl, a, n = r+cr, g+cg, bl+cb, a+ca, n+1
				}
			}
			if a <= 0 {
				continue
			}
			dst.SetNRGBA(x, y, color.NRGBA{
				R: uint8(min(255, r/a+0.5)),
				G: uint8(min(255, g/a+0.5)),
				B: uint8(min(255, bl/a+0.5)),
				A: uint8(min(255, a/n+0.5)),
			})
		}
	}
	return dst
}

func buildPreviewSheet(apkHi, deskHi, bgHi, fgHi *image.RGBA) *image.NRGBA {
	const W, H = 1120, 620
	canvas := image.NewNRGBA(image.Rect(0, 0, W, H))
	// Left half light surface (#FFFFFF), right half dark surface (#161B26).
	for y := range H {
		for x := range W {
			if x < W/2 {
				canvas.SetNRGBA(x, y, color.NRGBA{250, 251, 253, 255})
			} else {
				canvas.SetNRGBA(x, y, color.NRGBA{24, 28, 36, 255})
			}
		}
	}
	blit := func(src image.Image, ox, oy int) {
		sb := src.Bounds()
		for y := range sb.Dy() {
			for x := range sb.Dx() {
				sc := color.NRGBAModel.Convert(src.At(sb.Min.X+x, sb.Min.Y+y)).(color.NRGBA)
				if sc.A == 0 {
					continue
				}
				dx, dy := ox+x, oy+y
				if dx < 0 || dy < 0 || dx >= W || dy >= H {
					continue
				}
				dc := canvas.NRGBAAt(dx, dy)
				af := float64(sc.A) / 255.0
				canvas.SetNRGBA(dx, dy, color.NRGBA{
					R: uint8(float64(sc.R)*af + float64(dc.R)*(1-af) + 0.5),
					G: uint8(float64(sc.G)*af + float64(dc.G)*(1-af) + 0.5),
					B: uint8(float64(sc.B)*af + float64(dc.B)*(1-af) + 0.5),
					A: 255,
				})
			}
		}
	}
	// Composite circular adaptive Quest icon preview.
	adaptiveCircle := func(sz int) *image.NRGBA {
		bg := resizeArea(bgHi, sz)
		fg := resizeArea(fgHi, sz)
		out := image.NewNRGBA(image.Rect(0, 0, sz, sz))
		cx, cy := float64(sz)/2, float64(sz)/2
		r := float64(sz) * 0.48
		for y := range sz {
			for x := range sz {
				dx, dy := float64(x)+0.5-cx, float64(y)+0.5-cy
				dist := dx*dx + dy*dy
				if dist > r*r {
					continue
				}
				bc := bg.NRGBAAt(x, y)
				fc := fg.NRGBAAt(x, y)
				af := float64(fc.A) / 255.0
				out.SetNRGBA(x, y, color.NRGBA{
					R: uint8(float64(fc.R)*af + float64(bc.R)*(1-af) + 0.5),
					G: uint8(float64(fc.G)*af + float64(bc.G)*(1-af) + 0.5),
					B: uint8(float64(fc.B)*af + float64(bc.B)*(1-af) + 0.5),
					A: 255,
				})
			}
		}
		return out
	}

	apk220 := resizeArea(apkHi, 220)
	desk220 := resizeArea(deskHi, 220)
	circ160 := adaptiveCircle(160)

	// Light side (left): APK 220, Desktop 220, plus small sizes + Quest circle
	blit(apk220, 42, 48)
	blit(desk220, 294, 48)
	blit(circ160, 72, 310)
	blit(resizeArea(apkHi, 64), 282, 326)
	blit(resizeArea(apkHi, 32), 362, 342)
	blit(resizeArea(apkHi, 24), 410, 346)
	blit(resizeArea(deskHi, 64), 282, 408)
	blit(resizeArea(deskHi, 32), 362, 424)
	blit(resizeArea(deskHi, 24), 410, 428)
	blit(resizeArea(deskHi, 16), 448, 432)

	// Dark side (right): same comparison on dark taskbar / VR backdrop
	off := W / 2
	blit(apk220, off+42, 48)
	blit(desk220, off+294, 48)
	blit(circ160, off+72, 310)
	blit(resizeArea(apkHi, 64), off+282, 326)
	blit(resizeArea(apkHi, 32), off+362, 342)
	blit(resizeArea(apkHi, 24), off+410, 346)
	blit(resizeArea(deskHi, 64), off+282, 408)
	blit(resizeArea(deskHi, 32), off+362, 424)
	blit(resizeArea(deskHi, 24), off+410, 428)
	blit(resizeArea(deskHi, 16), off+448, 432)
	return canvas
}

func buildICO(images [][]byte) []byte {
	var out bytes.Buffer
	_ = binary.Write(&out, binary.LittleEndian, [3]uint16{0, 1, uint16(len(images))})
	offset := 6 + 16*len(images)
	for i, sz := range windowsIconSizes {
		dim := byte(sz)
		if sz >= 256 {
			dim = 0
		}
		out.Write([]byte{dim, dim, 0, 0})
		_ = binary.Write(&out, binary.LittleEndian, [2]uint16{1, 32})
		_ = binary.Write(&out, binary.LittleEndian, [2]uint32{uint32(len(images[i])), uint32(offset)})
		offset += len(images[i])
	}
	for _, p := range images {
		out.Write(p)
	}
	return out.Bytes()
}

// buildWinResSyso emits a COFF object (.syso) containing RT_ICON, RT_GROUP_ICON,
// VS_VERSIONINFO, and a PerMonitorV2 Windows manifest for Go's linker.
func buildWinResSyso(goarch string, iconPNGs [][]byte) ([]byte, error) {
	arch, ok := map[string]struct{ machine, relocation uint16 }{
		"amd64": {0x8664, 0x0003}, // IMAGE_REL_AMD64_ADDR32NB
		"arm64": {0xAA64, 0x0002}, // IMAGE_REL_ARM64_ADDR32NB
	}[goarch]
	if !ok {
		return nil, fmt.Errorf("unsupported arch %q", goarch)
	}
	const (
		rtIcon      = 3
		rtGroupIcon = 14
		rtVersion   = 16
		rtManifest  = 24
		langEnUS    = 0x0409
	)

	res := map[uint16]map[uint16][]byte{
		rtIcon:      {},
		rtVersion:   {1: buildVersionInfo()},
		rtManifest:  {1: []byte(winManifest)},
	}
	var group bytes.Buffer
	_ = binary.Write(&group, binary.LittleEndian, [3]uint16{0, 1, uint16(len(iconPNGs))})
	for i, img := range iconPNGs {
		id := uint16(i + 1)
		res[rtIcon][id] = img
		dim := byte(windowsIconSizes[i])
		if windowsIconSizes[i] >= 256 {
			dim = 0
		}
		group.Write([]byte{dim, dim, 0, 0})
		_ = binary.Write(&group, binary.LittleEndian, [2]uint16{1, 32})
		_ = binary.Write(&group, binary.LittleEndian, uint32(len(img)))
		_ = binary.Write(&group, binary.LittleEndian, id)
	}
	res[rtGroupIcon] = map[uint16][]byte{1: group.Bytes()}

	types := sortedKeys(res)
	dirSize := func(n int) int { return 16 + 8*n }
	size := dirSize(len(types))
	count := 0
	for _, t := range types {
		size += dirSize(len(res[t])) + len(res[t])*dirSize(1)
		count += len(res[t])
	}
	entriesAt := size
	dataAt := entriesAt + 16*count
	raw := make([]byte, dataAt)
	le := binary.LittleEndian
	setDir := func(at, n int) { le.PutUint16(raw[at+14:], uint16(n)) }

	var relocs []uint32
	var data bytes.Buffer
	setDir(0, len(types))
	next := dirSize(len(types))
	entry := entriesAt
	for i, t := range types {
		le.PutUint32(raw[16+8*i:], uint32(t))
		le.PutUint32(raw[16+8*i+4:], uint32(next)|0x80000000)
		ids := sortedKeys(res[t])
		idDir := next
		setDir(idDir, len(ids))
		next += dirSize(len(ids))
		for j, id := range ids {
			le.PutUint32(raw[idDir+16+8*j:], uint32(id))
			le.PutUint32(raw[idDir+16+8*j+4:], uint32(next)|0x80000000)
			setDir(next, 1)
			le.PutUint32(raw[next+16:], langEnUS)
			le.PutUint32(raw[next+20:], uint32(entry))
			next += dirSize(1)

			for data.Len()%8 != 0 {
				data.WriteByte(0)
			}
			le.PutUint32(raw[entry:], uint32(dataAt+data.Len()))
			le.PutUint32(raw[entry+4:], uint32(len(res[t][id])))
			relocs = append(relocs, uint32(entry))
			entry += 16
			data.Write(res[t][id])
		}
	}
	raw = append(raw, data.Bytes()...)
	for len(raw)%4 != 0 {
		raw = append(raw, 0)
	}

	var out bytes.Buffer
	const headerSize, sectionHeaderSize = 20, 40
	rawAt := headerSize + sectionHeaderSize
	relocAt := rawAt + len(raw)
	symbolsAt := relocAt + 10*len(relocs)
	_ = binary.Write(&out, le, struct {
		Machine, Sections                   uint16
		Time, Symbols, SymbolCount          uint32
		OptionalHeaderSize, Characteristics uint16
	}{arch.machine, 1, 0, uint32(symbolsAt), 1, 0, 0})
	_ = binary.Write(&out, le, struct {
		Name                                        [8]byte
		VirtualSize, VirtualAddress, RawSize, RawAt uint32
		RelocAt, LineNumbersAt                      uint32
		Relocs, LineNumbers                         uint16
		Characteristics                             uint32
	}{[8]byte{'.', 'r', 's', 'r', 'c'}, 0, 0, uint32(len(raw)), uint32(rawAt), uint32(relocAt), 0, uint16(len(relocs)), 0, 0x40000040})
	out.Write(raw)
	for _, r := range relocs {
		_ = binary.Write(&out, le, r)
		_ = binary.Write(&out, le, uint32(0))
		_ = binary.Write(&out, le, arch.relocation)
	}
	out.Write([]byte{'.', 'r', 's', 'r', 'c', 0, 0, 0})
	_ = binary.Write(&out, le, uint32(0))
	_ = binary.Write(&out, le, uint16(1))
	_ = binary.Write(&out, le, uint16(0))
	out.Write([]byte{3, 0})
	_ = binary.Write(&out, le, uint32(4))
	return out.Bytes(), nil
}

func sortedKeys[V any](m map[uint16]V) []uint16 {
	keys := make([]uint16, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	slices.Sort(keys)
	return keys
}

const winManifest = `<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <assemblyIdentity type="win32" name="ABPlayer.Desktop" version="1.0.0.0" processorArchitecture="*"/>
  <dependency>
    <dependentAssembly>
      <assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0" processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/>
    </dependentAssembly>
  </dependency>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
    </application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true/pm</dpiAware>
      <dpiAwareness xmlns="http://schemas.microsoft.com/SMI/2016/WindowsSettings">PerMonitorV2</dpiAwareness>
      <activeCodePage xmlns="http://schemas.microsoft.com/SMI/2019/WindowsSettings">UTF-8</activeCodePage>
    </windowsSettings>
  </application>
</assembly>
`

type verNode struct {
	key      string
	text     bool
	value    []byte
	valueLen int
	children []verNode
}

func (n verNode) encode() []byte {
	b := make([]byte, 6)
	for _, u := range utf16.Encode([]rune(n.key + "\x00")) {
		b = binary.LittleEndian.AppendUint16(b, u)
	}
	pad := func() {
		for len(b)%4 != 0 {
			b = append(b, 0)
		}
	}
	pad()
	b = append(b, n.value...)
	for _, child := range n.children {
		pad()
		b = append(b, child.encode()...)
	}
	binary.LittleEndian.PutUint16(b[0:], uint16(len(b)))
	binary.LittleEndian.PutUint16(b[2:], uint16(n.valueLen))
	if n.text {
		binary.LittleEndian.PutUint16(b[4:], 1)
	}
	return b
}

func buildVersionInfo() []byte {
	fixed := make([]byte, 52)
	le := binary.LittleEndian
	le.PutUint32(fixed[0:], 0xFEEF04BD)
	le.PutUint32(fixed[4:], 0x00010000)
	le.PutUint32(fixed[8:], 1<<16)
	le.PutUint32(fixed[12:], 0)
	copy(fixed[16:24], fixed[8:16])
	le.PutUint32(fixed[24:], 0x3F)
	le.PutUint32(fixed[32:], 0x00040004)
	le.PutUint32(fixed[36:], 1)

	var table []verNode
	for _, s := range [][2]string{
		{"CompanyName", "ABPlayer"},
		{"FileDescription", "ABPlayer Desktop"},
		{"FileVersion", "1.0.0.0"},
		{"InternalName", "ABPlayer-Desktop.exe"},
		{"OriginalFilename", "ABPlayer-Desktop.exe"},
		{"ProductName", "ABPlayer Desktop"},
		{"ProductVersion", "1.0.0.0"},
	} {
		text := utf16.Encode([]rune(s[1] + "\x00"))
		val := make([]byte, 2*len(text))
		for i, u := range text {
			le.PutUint16(val[2*i:], u)
		}
		table = append(table, verNode{key: s[0], text: true, value: val, valueLen: len(text)})
	}
	root := verNode{key: "VS_VERSION_INFO", value: fixed, valueLen: len(fixed), children: []verNode{
		{key: "StringFileInfo", text: true, children: []verNode{{key: "040904b0", text: true, children: table}}},
		{key: "VarFileInfo", text: true, children: []verNode{{key: "Translation", value: []byte{0x09, 0x04, 0xB0, 0x04}, valueLen: 4}}},
	}}
	return root.encode()
}
