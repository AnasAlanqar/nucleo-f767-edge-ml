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
  probable debugger disturbance.
- Linker warns about an RWX LOAD segment (harmless, not yet silenced).

## Phase 2: TFLite Micro benchmarks (matrix done, one check pending)
All 64 configurations ran on the board, N=50 each, git 9d78200
(results/bench_tflm.csv, raw logs in results/bench_logs/).

Correctness:
- CMSIS-NN and reference kernels give identical outputs in every configuration.
- sine: within 1 LSB of desktop TensorFlow 2.21.0.
- person: person image [-113, 113], no-person image [57, -57] ([no, yes]).
- person vs desktop: laptop build of TFLM, identical on 5,000 images
  (results/desktop_vs_board_person.csv). TF 2.21.0 rejects the upstream model.

Median speedups (-O2, caches on, arena in DTCM unless stated):

| comparison | sine | person |
|---|---|---|
| CMSIS-NN over reference | 1.46x (4880 to 3338 cycles) | 5.43x (397.2 to 73.1 ms) |
| both caches on vs off, CMSIS-NN | 3.24x | 3.46x |
| -O2 vs -Os, CMSIS-NN | 1.18x | 1.29x |
| -O2 vs -Os, reference | 1.68x | 4.72x |

- Arena in AXI SRAM vs DTCM (person, CMSIS-NN, -O2): +1.5 % with both caches
  on, +24.8 % with I-cache on and D-cache off.
- Observed: for person, D-cache on with I-cache off is
  slower than both off with reference kernels (1405 vs 969 ms).

## Phase 3: live demo (gate passed; LEDs confirmed by eye 2026-12-05)
- Fix chosen by you: USART interrupt reception instead of DMA. The DMA failure
  went away.
- results/protocol_live.csv 8/8, 500/500 pings at 2 Mbaud.
- 300 s: 1484/1484 frames, 4.95 FPS, median round trip 154.45 ms.
- Injection: 25/25 damaged frames rejected, no other failures.
- Fixed: transfer time was wrong for the frame after a truncated one.

## Phase 5: Rust (Embassy) firmware (gate passed)
- results/protocol_rust.csv: 12/12 checks, 500/500 pings at 921600.
- results/phase5_boot.txt: 216 MHz, DWT 215941118 cycles per timer second.
- No Ethernet: status data is served over serial (STATUS message).
- Button: 3 presses counted (results/phase5_button.txt, host/watch_button.py).
- LED light output: confirmed by you (reported 2026-12-05).
- The cycle count read 2.2 % low when taken right after reset; correct once
  taken 3 s later. Probably the probe session.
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

The board holds the C live firmware.

## Phase 4: ST Edge AI (done)
results/bench_stai.csv, 8 configurations: person 53.76 ms (TFLM 73.14 ms),
41152 B activations, outputs within 2 LSB of TFLM. Used the X-CUBE-AI 10.2.0
pack already on this machine; nothing was downloaded or installed.

## Waiting for you
3. Optional: webcam version of the GIF.
4. (done) Rust LEDs confirmed by you.
5. Ethernet cable (none yet, so status goes over serial).
6. MIT licence: confirmed.
7. GitHub publishing: approved; GIF is in.

## 2026-12-05: demo GIF from recorded video
Your choice: recorded video now, webcam later if needed. GIF made with
`live_demo.py --video` (CC BY 4.0 clip, see README), run in
results/video_demo.csv: 223/223 results, 4.48 FPS.

Published publicly 2026-12-05 with no-reply commit email (old hashes:
docs/commit-map.txt). C demo LEDs confirmed by you. Rust LEDs confirmed too. Open: optional webcam run.

## 2026-12-05: own person detector (done)
See docs/OWN_MODEL.md. personnet_small + ST Edge AI: 83.4 % and 65.1 ms vs the
stock 78.3 % and 73.1 ms, measured on the board over 5,000 images.
Open: why ExecuTorch is slower; the board currently holds that small ST firmware.
Next project: TinyGo on the F767ZI. Optional: Flutter front end.

## TinyGo (done)
F767ZI board support added (firmware-go/board/install.py); C/Rust/Go kernels
compared on the board (docs/GO.md, results/bench_go.csv).
Next if wanted: LEDs/button demo or the serial protocol in Go; Flutter front end.

## Zephyr (done)
firmware-zephyr/, docs/ZEPHYR.md, results/zephyr_*.csv. Button toggles the
control priority and blue LED: confirmed by hand.
