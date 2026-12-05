// Go side of the kernel comparison. Same loops as firmware-c/src/kernels.c and
// the "indexed" Rust kernels; same output format, so the same checks apply.
package main

import (
	_ "embed"
	"device/arm"
	"machine"
	"runtime/volatile"
	"unsafe"
)

const (
	nMat, nTaps, nSamples, nFFT = 64, 64, 256, 256
	runs, warmup                = 101, 5
)

//go:embed mat_a.bin
var rawA string

//go:embed mat_b.bin
var rawB string

//go:embed fir_h.bin
var rawH string

//go:embed fir_x.bin
var rawX string

//go:embed fft_x.bin
var rawFFT string

//go:embed fft_tw.bin
var rawTw string

var (
	a, b      [nMat * nMat]int8
	c         [nMat * nMat]int32
	h         [nTaps]int16
	x, y      [nSamples]int16
	fftIn, ft [2 * nFFT]float32
	tw        [nFFT]float32
)

//go:noinline
func matmulS8(a, b []int8, c []int32) {
	for i := 0; i < nMat; i++ {
		for j := 0; j < nMat; j++ {
			acc := int32(0)
			for k := 0; k < nMat; k++ {
				acc += int32(a[i*nMat+k]) * int32(b[k*nMat+j])
			}
			c[i*nMat+j] = acc
		}
	}
}

//go:noinline
func firQ15(h, x, y []int16) {
	for n := 0; n < nSamples; n++ {
		acc := int64(0)
		taps := nTaps
		if n+1 < nTaps {
			taps = n + 1
		}
		for k := 0; k < taps; k++ {
			acc += int64(int32(h[k]) * int32(x[n-k]))
		}
		acc >>= 15
		if acc > 32767 {
			acc = 32767
		}
		if acc < -32768 {
			acc = -32768
		}
		y[n] = int16(acc)
	}
}

// float32(...) forbids fusing multiply and add, which Go otherwise allows; the
// C and Rust builds do not fuse either.
//
//go:noinline
func fftF32(d, tw []float32) {
	j := 0
	for i := 1; i < nFFT; i++ {
		bit := nFFT >> 1
		for ; j&bit != 0; bit >>= 1 {
			j ^= bit
		}
		j ^= bit
		if i < j {
			d[2*i], d[2*j] = d[2*j], d[2*i]
			d[2*i+1], d[2*j+1] = d[2*j+1], d[2*i+1]
		}
	}
	for length := 2; length <= nFFT; length <<= 1 {
		half, step := length/2, nFFT/length
		for i := 0; i < nFFT; i += length {
			for k := 0; k < half; k++ {
				wr, wi := tw[2*k*step], tw[2*k*step+1]
				p, q := 2*(i+k), 2*(i+k+half)
				tr := float32(d[q]*wr) - float32(d[q+1]*wi)
				ti := float32(d[q]*wi) + float32(d[q+1]*wr)
				d[q] = d[p] - tr
				d[q+1] = d[p+1] - ti
				d[p] += tr
				d[p+1] += ti
			}
		}
	}
}

func reg(addr uintptr) *volatile.Register32 { return (*volatile.Register32)(unsafe.Pointer(addr)) }

// TinyGo leaves the caches off; the C and Rust firmware turn both on.
func enableCaches() {
	arm.Asm("dsb")
	arm.Asm("isb")
	reg(0xE000EF50).Set(0) // invalidate I-cache
	arm.Asm("dsb")
	arm.Asm("isb")
	reg(0xE000ED14).SetBits(1 << 17) // I-cache on
	reg(0xE000ED84).Set(0)           // select L1 data cache
	arm.Asm("dsb")
	id := reg(0xE000ED80).Get()
	sets, ways := (id>>13)&0x7FFF, (id>>3)&0x3FF
	for s := uint32(0); s <= sets; s++ {
		for w := uint32(0); w <= ways; w++ {
			reg(0xE000EF60).Set(s<<5 | w<<30) // invalidate by set/way (4-way, 32 B lines)
		}
	}
	arm.Asm("dsb")
	reg(0xE000ED14).SetBits(1 << 16) // D-cache on
	arm.Asm("dsb")
	arm.Asm("isb")
}

var cycleCount = reg(0xE0001004)

func out(s string) { machine.Serial.Write([]byte(s)) }

func dec(v uint32) {
	var buf [10]byte
	i := len(buf)
	for {
		i--
		buf[i] = byte('0' + v%10)
		v /= 10
		if v == 0 {
			break
		}
	}
	machine.Serial.Write(buf[i:])
}

func dump(name string, n int, word func(int) uint32) {
	const hex = "0123456789abcdef"
	for i := 0; i < n; i += 8 {
		out("OUT," + name + ",")
		dec(uint32(i))
		for k := i; k < i+8 && k < n; k++ {
			v := word(k)
			buf := [9]byte{','}
			for d := 0; d < 8; d++ {
				buf[1+d] = hex[(v>>(28-4*d))&15]
			}
			machine.Serial.Write(buf[:])
		}
		out("\r\n")
	}
}

func timeKernel(name string, prep, run func()) {
	var cycles [runs]uint32
	for i := -warmup; i < runs; i++ {
		prep()
		arm.Asm("dsb")
		arm.Asm("isb")
		t0 := cycleCount.Get()
		run()
		arm.Asm("dsb")
		d := cycleCount.Get() - t0
		if i >= 0 {
			cycles[i] = d
		}
	}
	for i := 1; i < runs; i++ { // insertion sort
		for k := i; k > 0 && cycles[k] < cycles[k-1]; k-- {
			cycles[k], cycles[k-1] = cycles[k-1], cycles[k]
		}
	}
	out("CSV," + name)
	for _, v := range []uint32{cycles[0], cycles[runs/2], cycles[runs-1], runs} {
		out(",")
		dec(v)
	}
	out("," + gitHash + "\r\n")
}

var gitHash = "unknown" // set with -ldflags

func le16(s string, i int) int16   { return int16(uint16(s[2*i]) | uint16(s[2*i+1])<<8) }
func lef32(s string, i int) float32 {
	v := uint32(s[4*i]) | uint32(s[4*i+1])<<8 | uint32(s[4*i+2])<<16 | uint32(s[4*i+3])<<24
	return *(*float32)(unsafe.Pointer(&v))
}

func main() {
	enableCaches()
	reg(0xE000ED88).SetBits(0xF << 20) // allow FPU instructions
	reg(0xE000EDFC).SetBits(1 << 24)   // trace enable
	reg(0xE0001FB0).Set(0xC5ACCE55)    // unlock DWT
	reg(0xE0001000).SetBits(1)         // cycle counter on
	machine.Serial.Configure(machine.UARTConfig{BaudRate: 921600})
	out("\r\n=== BOOT kernels_go ===\r\n")

	for i := range a {
		a[i], b[i] = int8(rawA[i]), int8(rawB[i])
	}
	for i := range h {
		h[i] = le16(rawH, i)
	}
	for i := range x {
		x[i] = le16(rawX, i)
	}
	for i := range fftIn {
		fftIn[i] = lef32(rawFFT, i)
	}
	for i := range tw {
		tw[i] = lef32(rawTw, i)
	}

	matmul := func() { matmulS8(a[:], b[:], c[:]) }
	fir := func() { firQ15(h[:], x[:], y[:]) }
	prep := func() { ft = fftIn }
	fft := func() { fftF32(ft[:], tw[:]) }

	matmul()
	dump("matmul", len(c), func(i int) uint32 { return uint32(c[i]) })
	fir()
	dump("fir", len(y), func(i int) uint32 { return uint32(int32(y[i])) })
	prep()
	fft()
	dump("fft", len(ft), func(i int) uint32 { return *(*uint32)(unsafe.Pointer(&ft[i])) })

	timeKernel("matmul", func() {}, matmul)
	timeKernel("fir", func() {}, fir)
	timeKernel("fft", prep, fft)
	out("DONE\r\n")
	for {
		arm.Asm("wfe")
	}
}
