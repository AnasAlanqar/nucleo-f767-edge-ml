# Progress

## Phase 0: recon (done)
Board: NUCLEO-F767ZI, ST-LINK/V2.1, chip 0x451, VCP /dev/ttyACM0. Pre-project
flash backed up outside the repo (~/nucleo-f767-flash-backup/).
No Ethernet cable yet: ask again before the phase 5 dashboard.

## Phase 1: C bring-up (done, gate passed)
Passed on hardware (results/phase1_selftest.txt):
- 216 MHz, over-drive, 7 WS, I/D-cache on, VCP at 921600
- DWT vs SysTick, LSE cross-check, LED pin readback, RNG, die temperature, CRC
- Laptop clock check: -56 ppm (results/clock_check.csv, git=nogit build)
- Button toggles LD2 (results/phase1_button.txt)

Open:
- LED light output not visually confirmed (pin readback and button toggle are logged).
- First boot with a freshly started LSE read +0.127 %; later runs +0.003 %.
  Suspected LSE settling (2 s delay added); not reproduced or proven.
- A clock check by reading uwTick over SWD read -0.79 % and was discarded;
  probable debugger disturbance, not proven.
- Linker warns about an RWX LOAD segment (harmless, not yet silenced).

## Phase 2: TFLite Micro benchmarks (matrix done, one check pending)
All 64 configurations ran on the board, N=50 each, git 9d78200
(results/bench_tflm.csv, raw logs in results/bench_logs/).

Correctness:
- CMSIS-NN and reference kernels give identical outputs in every configuration.
- sine: within 1 LSB of desktop TensorFlow 2.21.0.
- person: person image [-113, 113], no-person image [57, -57] ([no, yes]).
- person vs desktop: NOT MEASURED (TF 2.21.0 rejects the upstream model).

Median speedups (-O2, caches on, arena in DTCM unless stated):

| comparison | sine | person |
|---|---|---|
| CMSIS-NN over reference | 1.46x (4880 to 3338 cycles) | 5.43x (397.2 to 73.1 ms) |
| both caches on vs off, CMSIS-NN | 3.24x | 3.46x |
| -O2 vs -Os, CMSIS-NN | 1.18x | 1.29x |
| -O2 vs -Os, reference | 1.68x | 4.72x |

- Arena in AXI SRAM vs DTCM (person, CMSIS-NN, -O2): +1.5 % with both caches
  on, +24.8 % with I-cache on and D-cache off.
- Observed, cause not investigated: for person, D-cache on with I-cache off is
  slower than both off with reference kernels (1405 vs 969 ms).

## Phase 3: live demo (STOPPED, gate not passed)
Live firmware boots; host-to-board messages mostly fail.

Exact result (results/protocol_live.csv, 2 Mbaud):
`[FAIL] ping_echo 11/500`, `[FAIL] stats None`, `[FAIL] recovers_after_noise`,
`[FAIL] error_counters None`. Typical bad reply: `a55a7f0100014a35` (ERROR, bad CRC).

Tried:
- 921600 instead of 2000000 baud: same failure (uart_errors 0 at both).
- `volatile` receive ring: same failure (reverted).
- Read the DMA ring over SWD after three 39-byte pings: all bytes exactly as
  sent, while 2 of the 3 replies were CRC errors.

Hypothesis, NOT verified: the main loop trusts DMA NDTR and reads a ring byte
before the DMA write has reached DTCM, so it parses a stale byte.

Options:
1. (recommended) Replace DMA reception with a USART3 RXNE interrupt and ring
   buffer. Simple; about 1080 CPU cycles per byte available at 2 Mbaud.
2. Keep DMA, consume only on USART idle-line / DMA half and full events.
3. Keep DMA, move the ring to non-cacheable SRAM and re-test (cheap, but does
   not remove the suspected race).

## Phase 5: Rust (Embassy) firmware (gate passed)
- results/protocol_rust.csv: 12/12 checks, 500/500 pings at 921600.
- results/phase5_boot.txt: 216 MHz, DWT 215941118 cycles per timer second.
- No Ethernet: status data is served over serial (STATUS message).
- Button: 3 presses counted (results/phase5_button.txt, host/watch_button.py).
- Not verified: LED light output (needs your eyes).
- The cycle count read 2.2 % low when taken right after reset; correct once
  taken 3 s later. Probably the probe session, not proven.
- Note for phase 3: this firmware receives by DMA without errors on the same
  board and cable, using Embassy's ring-buffered UART.

## Phase 6: C vs Rust (done, gate passed)
results/bench_c_vs_rust.csv, docs/C_VS_RUST.md, docs/figures/c_vs_rust.png.
All outputs verified before timing. No overall winner claimed.
Fixed on the way: Rust builds embedded a stale git hash (rows re-measured).

## Phase 7: write-up (done except what phase 3 blocks)
README written. Fresh local clone: setup.sh, all C targets (both kernel sets),
Rust release build and 26 host tests pass. README TFLM figures re-checked
against the CSV. Not re-run from the fresh clone: anything on the board.

Next: pick the phase 3 fix, then live latency, 5-minute stability, GIF.
The board currently holds the Rust firmware.

## Waiting for you
1. Person model desktop check: tflite-runtime 2.14.0 (approved, tried) rejects
   the model with the same "quantized_dimension must be in range [0, 1)" error
   as TF 2.21.0; uninstalled again. Next idea, untested: build TFLM's own host
   library and compare with that (a weaker, same-codebase check), or leave it
   "not measured".
2. Phase 4 (ST Edge AI / X-CUBE-AI): yes or no; needs your ST account.
3. Live demo with a person in front of the webcam, and the GIF.
4. Say whether the blue LED toggled and green blinked on the Rust firmware.
5. Ethernet cable (none yet, so status goes over serial).
6. Confirm the MIT licence.
7. GitHub publishing (nothing has been pushed).
8. Phase 3: pick a fix option above.
