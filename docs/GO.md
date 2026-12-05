# Go on the NUCLEO-F767ZI (TinyGo)

TinyGo 0.45.0 (Go 1.27.4). Same three kernels, inputs and output checks as
[C vs Rust](C_VS_RUST.md).

## Board support
TinyGo has the device files for the STM32F767 but no board.
`firmware-go/board/install.py` adds `nucleo-f767zi`, derived from TinyGo's
F7x2 support, with three changes: the 8 MHz clock input is used in bypass mode
(it comes from the ST-LINK), over-drive is enabled for 216 MHz, and APB1 runs at
54 MHz as in the C and Rust firmware.

Two things TinyGo does not do by default, which matter a lot on a Cortex-M7:
- **Caches are off.** The program turns on the instruction and data caches.
- **Float math is done in software.** The `cortex-m7` target is soft-float. The
  second target, `nucleo-f767zi-fpu`, uses the FPU.

## Results
Median cycles at 216 MHz, 101 runs, `-opt=2`. Integer outputs match numpy
exactly; the FFT output is bit-identical to the C and Rust builds
(`results/bench_go.csv`, `results/bench_c_vs_rust.csv`).

| kernel | C -O3 | C -O3 -funroll-loops | Rust | Go (FPU) | Go (FPU, no bounds checks) | Go (default target) |
|---|---|---|---|---|---|---|
| int8 matmul 64x64 | 953239 | 641808 | 543605 (indexed) | 559840 | 559846 | 559840 |
| Q15 FIR, 64 taps | 55583 | 41903 | 38577 (iterator) | 42369 | 42369 | 42370 |
| float FFT, 256 | 30228 | 25425 | 30125 (indexed) | 34809 | 28647 | 750830 |

- With the FPU on, Go is in the same range as C and Rust on these kernels.
- The default target makes the FFT about 22 times slower.
- `-opt=z` (TinyGo's default) costs up to 2.2x on matmul against `-opt=2`.
- `fftF32` wraps each product in `float32()`: Go may otherwise fuse multiply and
  add, which C (`-ffp-contract=off`) and Rust here do not.
- These are three small loops. They say nothing about the garbage collector,
  goroutines or interrupt latency.

## Reproduce
```sh
python3 firmware-go/board/install.py /path/to/tinygo   # default ~/.local/opt/tinygo
host/.venv/bin/python host/run_kernels_go.py          # builds, flashes, checks, times
```
Go is expected in `~/.local/opt/go`; set `TINYGOROOT` if TinyGo is elsewhere.
