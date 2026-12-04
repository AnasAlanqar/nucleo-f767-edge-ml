# Architecture notes

## Clocks
HSE bypass 8 MHz (ST-LINK MCO) -> PLL M=4 N=216 P=2 Q=9: SYSCLK/HCLK 216 MHz,
APB1 54, APB2 108, 48 MHz for RNG. Voltage scale 1, over-drive, 7 wait states.
VCP is USART3 at 921600 baud (actual 915254, -0.69 %, from the divider).

## Memory
| Region | Address | Use |
|---|---|---|
| Flash (AXI interface) | 0x08000000 | code, constants |
| DTCM 128 KB | 0x20000000 | .data, .bss, heap, stack |
| AXI SRAM 384 KB | 0x20020000 | `.axi_bss` buffers (not zeroed) |
| ITCM 16 KB | 0x00000000 | unused |

DTCM is never cached; the D-cache only affects AXI SRAM and flash data.

## ART accelerator
ART and its prefetch are enabled as requested, but they only act on flash
accessed over the ITCM interface (0x00200000). This project links at
0x08000000, so code speed depends on the L1 I-cache, and the cache on/off
benchmarks measure the cache without ART mixed in.

## Timing
`bench.h` extends DWT->CYCCNT to 64 bits; SysTick polls it every millisecond.

## Clock verification
- DWT vs SysTick: same clock source, so it checks configuration only.
- TIM5 capture of the LSE crystal: independent on-chip reference.
- `host/check_clock.py`: board tick vs laptop clock over serial.

## Firmware targets
| Target | Purpose |
|---|---|
| `bringup` | self-tests |
| `bench_sine`, `bench_person` | TFLM timing (`host/run_bench.py`) |
| `kernels` (C and Rust) | C vs Rust (`host/run_kernels.py`) |
| `live` | webcam demo; reception currently fails (PROGRESS.md) |
| `firmware-rust` main | Embassy bring-up and protocol |
