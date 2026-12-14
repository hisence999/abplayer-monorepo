package qrcode

import "errors"

// Matrix holds a standard ISO/IEC 18004 QR code bitmap (true = dark module).
type Matrix struct {
	Version int
	Size    int
	Modules []bool
}

// At returns whether the module at (x, y) is dark.
func (m *Matrix) At(x, y int) bool {
	if x < 0 || y < 0 || x >= m.Size || y >= m.Size {
		return false
	}
	return m.Modules[y*m.Size+x]
}

type versionSpec struct {
	version       int
	totalCodeword int
	ecPerBlock    int
	g1Blocks      int
	g1Data        int
	g2Blocks      int
	g2Data        int
	align         []int
}

// ISO/IEC 18004 Table 9 specs for Error Correction Level L (Versions 1..10).
var specsL = []versionSpec{
	{1, 26, 7, 1, 19, 0, 0, nil},
	{2, 44, 10, 1, 34, 0, 0, []int{6, 18}},
	{3, 70, 15, 1, 55, 0, 0, []int{6, 22}},
	{4, 100, 20, 1, 80, 0, 0, []int{6, 26}},
	{5, 134, 26, 1, 108, 0, 0, []int{6, 30}},
	{6, 172, 18, 2, 68, 0, 0, []int{6, 34}},
	{7, 196, 20, 2, 78, 0, 0, []int{6, 22, 38}},
	{8, 242, 24, 2, 97, 0, 0, []int{6, 24, 42}},
	{9, 292, 30, 2, 116, 0, 0, []int{6, 26, 46}},
	{10, 346, 18, 2, 68, 2, 69, []int{6, 28, 50}},
}

// Encode creates a scannable ISO/IEC 18004 QR code (Byte mode, ECC Level L) for text up to 271 bytes.
func Encode(text string) (*Matrix, error) {
	payload := []byte(text)
	if len(payload) == 0 {
		return nil, errors.New("qrcode: empty payload")
	}

	var spec *versionSpec
	for i := range specsL {
		sp := &specsL[i]
		dataCap := sp.g1Blocks*sp.g1Data + sp.g2Blocks*sp.g2Data
		headerBits := 4 + 8 // mode(4) + count(8 for v1..v9)
		if sp.version >= 10 {
			headerBits = 4 + 16
		}
		if (headerBits+len(payload)*8+7)/8 <= dataCap {
			spec = sp
			break
		}
	}
	if spec == nil {
		return nil, errors.New("qrcode: payload too long (max 271 bytes)")
	}

	dataCodewords := buildDataCodewords(payload, spec)
	interleaved := interleaveWithEC(dataCodewords, spec)

	size := 17 + 4*spec.version
	base := make([]bool, size*size)
	fn := make([]bool, size*size)

	placeFunctionPatterns(base, fn, size, spec)
	placeDataBits(base, fn, size, interleaved)

	bestMask := 0
	bestScore := int(^uint(0) >> 1)
	var bestModules []bool

	for mask := 0; mask < 8; mask++ {
		cand := make([]bool, len(base))
		copy(cand, base)
		applyMask(cand, fn, size, mask)
		placeFormatInfo(cand, size, mask)
		if spec.version >= 7 {
			placeVersionInfo(cand, size, spec.version)
		}
		score := penaltyScore(cand, size)
		if score < bestScore {
			bestScore = score
			bestMask = mask
			bestModules = cand
		}
	}
	_ = bestMask
	return &Matrix{
		Version: spec.version,
		Size:    size,
		Modules: bestModules,
	}, nil
}

func buildDataCodewords(payload []byte, spec *versionSpec) []byte {
	totalData := spec.g1Blocks*spec.g1Data + spec.g2Blocks*spec.g2Data
	var bits []bool
	appendBits := func(val, n int) {
		for i := n - 1; i >= 0; i-- {
			bits = append(bits, ((val>>i)&1) == 1)
		}
	}

	// Byte mode indicator: 0100
	appendBits(0x4, 4)
	if spec.version >= 10 {
		appendBits(len(payload), 16)
	} else {
		appendBits(len(payload), 8)
	}
	for _, b := range payload {
		appendBits(int(b), 8)
	}

	maxBits := totalData * 8
	term := maxBits - len(bits)
	if term > 4 {
		term = 4
	}
	appendBits(0, term)
	for len(bits)%8 != 0 {
		bits = append(bits, false)
	}

	out := make([]byte, 0, totalData)
	for i := 0; i < len(bits); i += 8 {
		var b byte
		for j := 0; j < 8; j++ {
			b <<= 1
			if bits[i+j] {
				b |= 1
			}
		}
		out = append(out, b)
	}
	padBytes := [2]byte{0xEC, 0x11}
	for idx := 0; len(out) < totalData; idx++ {
		out = append(out, padBytes[idx&1])
	}
	return out
}

func interleaveWithEC(data []byte, spec *versionSpec) []byte {
	type block struct {
		data []byte
		ec   []byte
	}
	var blocks []block
	pos := 0
	for i := 0; i < spec.g1Blocks; i++ {
		d := data[pos : pos+spec.g1Data]
		pos += spec.g1Data
		blocks = append(blocks, block{data: d, ec: rsEncode(d, spec.ecPerBlock)})
	}
	for i := 0; i < spec.g2Blocks; i++ {
		d := data[pos : pos+spec.g2Data]
		pos += spec.g2Data
		blocks = append(blocks, block{data: d, ec: rsEncode(d, spec.ecPerBlock)})
	}

	out := make([]byte, 0, spec.totalCodeword)
	maxData := spec.g1Data
	if spec.g2Data > maxData {
		maxData = spec.g2Data
	}
	for i := 0; i < maxData; i++ {
		for _, blk := range blocks {
			if i < len(blk.data) {
				out = append(out, blk.data[i])
			}
		}
	}
	for i := 0; i < spec.ecPerBlock; i++ {
		for _, blk := range blocks {
			out = append(out, blk.ec[i])
		}
	}
	return out
}

// GF(256) with primitive polynomial 0x11D.
var gfExp [512]byte
var gfLog [256]byte

func init() {
	x := 1
	for i := 0; i < 255; i++ {
		gfExp[i] = byte(x)
		gfLog[x] = byte(i)
		x <<= 1
		if x >= 256 {
			x ^= 0x11D
		}
	}
	for i := 255; i < 512; i++ {
		gfExp[i] = gfExp[i-255]
	}
}

func gfMul(a, b byte) byte {
	if a == 0 || b == 0 {
		return 0
	}
	return gfExp[int(gfLog[a])+int(gfLog[b])]
}

func rsGenerator(degree int) []byte {
	poly := []byte{1}
	for i := 0; i < degree; i++ {
		next := make([]byte, len(poly)+1)
		root := gfExp[i]
		for j := range poly {
			next[j] ^= poly[j]
			next[j+1] ^= gfMul(poly[j], root)
		}
		poly = next
	}
	return poly
}

func rsEncode(data []byte, ecLen int) []byte {
	gen := rsGenerator(ecLen)
	rem := make([]byte, ecLen)
	for _, b := range data {
		factor := b ^ rem[0]
		copy(rem, rem[1:])
		rem[ecLen-1] = 0
		if factor != 0 {
			for j := 0; j < ecLen; j++ {
				rem[j] ^= gfMul(gen[j+1], factor)
			}
		}
	}
	return rem
}

func placeFunctionPatterns(mod, fn []bool, size int, spec *versionSpec) {
	setFn := func(x, y int, dark bool) {
		if x >= 0 && y >= 0 && x < size && y < size {
			mod[y*size+x] = dark
			fn[y*size+x] = true
		}
	}
	placeFinder := func(ox, oy int) {
		for dy := -1; dy <= 7; dy++ {
			for dx := -1; dx <= 7; dx++ {
				x, y := ox+dx, oy+dy
				if x < 0 || y < 0 || x >= size || y >= size {
					continue
				}
				inBorder := dx == -1 || dx == 7 || dy == -1 || dy == 7
				dark := !inBorder && (dx == 0 || dx == 6 || dy == 0 || dy == 6 || (dx >= 2 && dx <= 4 && dy >= 2 && dy <= 4))
				setFn(x, y, dark)
			}
		}
	}
	placeFinder(0, 0)
	placeFinder(size-7, 0)
	placeFinder(0, size-7)

	// Timing patterns
	for i := 8; i < size-8; i++ {
		dark := i%2 == 0
		if !fn[6*size+i] {
			setFn(i, 6, dark)
		}
		if !fn[i*size+6] {
			setFn(6, i, dark)
		}
	}

	// Alignment patterns
	for _, cy := range spec.align {
		for _, cx := range spec.align {
			if fn[cy*size+cx] {
				continue
			}
			for dy := -2; dy <= 2; dy++ {
				for dx := -2; dx <= 2; dx++ {
					adx, ady := dx, dy
					if adx < 0 {
						adx = -adx
					}
					if ady < 0 {
						ady = -ady
					}
					dist := adx
					if ady > dist {
						dist = ady
					}
					setFn(cx+dx, cy+dy, dist == 0 || dist == 2)
				}
			}
		}
	}

	// Reserve format info areas and dark module
	for i := 0; i <= 8; i++ {
		if i != 6 {
			setFn(8, i, false)
			setFn(i, 8, false)
		}
	}
	for i := 0; i < 8; i++ {
		setFn(size-1-i, 8, false)
	}
	for i := 0; i < 7; i++ {
		setFn(8, size-1-i, false)
	}
	setFn(8, size-8, true) // Dark module

	// Reserve version info areas for version >= 7
	if spec.version >= 7 {
		for i := 0; i < 6; i++ {
			for j := 0; j < 3; j++ {
				setFn(size-11+j, i, false)
				setFn(i, size-11+j, false)
			}
		}
	}
}

func placeDataBits(mod, fn []bool, size int, codewords []byte) {
	bitIdx := 0
	totalBits := len(codewords) * 8
	upward := true
	for right := size - 1; right >= 1; right -= 2 {
		if right == 6 {
			right = 5
		}
		for step := 0; step < size; step++ {
			y := step
			if upward {
				y = size - 1 - step
			}
			for dx := 0; dx < 2; dx++ {
				x := right - dx
				if fn[y*size+x] {
					continue
				}
				var dark bool
				if bitIdx < totalBits {
					dark = ((codewords[bitIdx>>3] >> (7 - (bitIdx & 7))) & 1) == 1
					bitIdx++
				}
				mod[y*size+x] = dark
			}
		}
		upward = !upward
	}
}

func applyMask(mod, fn []bool, size, mask int) {
	for y := 0; y < size; y++ {
		for x := 0; x < size; x++ {
			if fn[y*size+x] {
				continue
			}
			var invert bool
			switch mask {
			case 0:
				invert = (y+x)%2 == 0
			case 1:
				invert = y%2 == 0
			case 2:
				invert = x%3 == 0
			case 3:
				invert = (y+x)%3 == 0
			case 4:
				invert = (y/2+x/3)%2 == 0
			case 5:
				invert = (y*x)%2+(y*x)%3 == 0
			case 6:
				invert = ((y*x)%2+(y*x)%3)%2 == 0
			case 7:
				invert = ((y+x)%2+(y*x)%3)%2 == 0
			}
			if invert {
				mod[y*size+x] = !mod[y*size+x]
			}
		}
	}
}

func formatBitsL(mask int) int {
	// ECC Level L = 01 (binary)
	data := (0x01 << 3) | (mask & 0x07)
	rem := data << 10
	for i := 14; i >= 10; i-- {
		if (rem & (1 << i)) != 0 {
			rem ^= 0x537 << (i - 10)
		}
	}
	return ((data << 10) | rem) ^ 0x5412
}

func placeFormatInfo(mod []bool, size, mask int) {
	bits := formatBitsL(mask)
	bit := func(i int) bool { return ((bits >> i) & 1) == 1 }

	// Top-left around finder (MSB=14 .. LSB=0)
	coordsA := [15][2]int{
		{8, 0}, {8, 1}, {8, 2}, {8, 3}, {8, 4}, {8, 5}, {8, 7}, {8, 8},
		{7, 8}, {5, 8}, {4, 8}, {3, 8}, {2, 8}, {1, 8}, {0, 8},
	}
	for i, c := range coordsA {
		mod[c[1]*size+c[0]] = bit(i)
	}
	// Bottom-left and top-right copies
	for i := 0; i < 8; i++ {
		mod[8*size+(size-1-i)] = bit(i)
	}
	for i := 8; i < 15; i++ {
		mod[(size-15+i)*size+8] = bit(i)
	}
}

func versionBits(v int) int {
	rem := v << 12
	for i := 17; i >= 12; i-- {
		if (rem & (1 << i)) != 0 {
			rem ^= 0x1F25 << (i - 12)
		}
	}
	return (v << 12) | rem
}

func placeVersionInfo(mod []bool, size, v int) {
	bits := versionBits(v)
	for i := 0; i < 18; i++ {
		dark := ((bits >> i) & 1) == 1
		a := size - 11 + i%3
		b := i / 3
		mod[b*size+a] = dark
		mod[a*size+b] = dark
	}
}

func penaltyScore(mod []bool, size int) int {
	score := 0
	// Rule 1: 5+ consecutive same-color modules in rows/cols
	for y := 0; y < size; y++ {
		run := 1
		for x := 1; x < size; x++ {
			if mod[y*size+x] == mod[y*size+x-1] {
				run++
				if run == 5 {
					score += 3
				} else if run > 5 {
					score++
				}
			} else {
				run = 1
			}
		}
	}
	for x := 0; x < size; x++ {
		run := 1
		for y := 1; y < size; y++ {
			if mod[y*size+x] == mod[(y-1)*size+x] {
				run++
				if run == 5 {
					score += 3
				} else if run > 5 {
					score++
				}
			} else {
				run = 1
			}
		}
	}
	// Rule 2: 2x2 same-color blocks
	for y := 0; y < size-1; y++ {
		for x := 0; x < size-1; x++ {
			c := mod[y*size+x]
			if c == mod[y*size+x+1] && c == mod[(y+1)*size+x] && c == mod[(y+1)*size+x+1] {
				score += 3
			}
		}
	}
	// Rule 4: dark/light balance
	darkCount := 0
	for _, m := range mod {
		if m {
			darkCount++
		}
	}
	pct := darkCount * 100 / (size * size)
	diff := pct - 50
	if diff < 0 {
		diff = -diff
	}
	score += (diff / 5) * 10
	return score
}
