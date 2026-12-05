# Edge AI on the NUCLEO-F767ZI

A measured study of machine learning on an Arm Cortex-M7 (STM32F767ZI at
216 MHz): TensorFlow Lite Micro with and without CMSIS-NN, the effect of
caches, optimisation level and memory placement, a Rust (Embassy) port of the
board support and serial protocol, and a C vs Rust kernel comparison. Every
number below comes from a run on the board, saved under `results/`.

**Status:** benchmarks, live demo, Rust firmware, C vs Rust study and our own
TinyML person detector are done. Open items are under Limitations.

```mermaid
flowchart LR
  subgraph Host
    B[run_bench.py / run_kernels.py] --> C[(results/*.csv)]
    C --> P[plot scripts]
    T[test_board.py]
    W[webcam + live_demo.py]
  end
  subgraph STM32F767ZI
    M[C firmware: TFLM benchmark, kernels, live]
    R[Rust firmware: Embassy, protocol, kernels]
  end
  B -- "probe-rs (SWD)" --> M
  B -- "probe-rs (SWD)" --> R
  M -- "serial CSV" --> B
  R -- "serial CSV" --> B
  T <-- "framed serial protocol" --> R
  W <-- "96x96 frames / scores, 2 Mbaud" --> M
```

## TensorFlow Lite Micro

Person detection (int8, 96x96) and the sine "hello world" model. Median of 50
runs, 216 MHz, -O2, both caches on, arena in DTCM:

| model | reference kernels | CMSIS-NN | speedup | arena used |
|---|---|---|---|---|
| person | 397.2 ms | 73.1 ms | 5.43x | 82308 B |
| sine | 4880 cycles | 3338 cycles | 1.46x | 804 B |

Arena size shown is for CMSIS-NN (reference: 82292 B and 708 B).

![kernels and caches](docs/figures/person_kernels_caches.png)
![optimisation and arena](docs/figures/person_opt_arena.png)

- Both caches on vs both off (person, CMSIS-NN): 253.3 to 73.1 ms.
- `-Os` instead of `-O2`: 94.7 ms with CMSIS-NN, 1874.6 ms with reference kernels.
- Arena in AXI SRAM instead of DTCM: 74.3 ms with both caches on; 184.7 vs
  148.0 ms with only the I-cache on.
- With reference kernels, D-cache alone was slower (1405 ms) than no cache
  (969 ms).

All 64 configurations: [table](docs/bench_tflm_table.md),
`results/bench_tflm.csv`. Reference and CMSIS-NN outputs were identical in
every configuration. The sine model is within 1 LSB of desktop TensorFlow
2.21.0.

## ST Edge AI Core vs TensorFlow Lite Micro

Same board, models and test inputs; both caches on, buffers in DTCM, 50 runs.
ST Edge AI Core 2.2.0 (X-CUBE-AI 10.2.0), `results/bench_stai.csv`; TFLM rows
are CMSIS-NN at -O2 from `results/bench_tflm.csv`.

| | TFLM + CMSIS-NN | ST Edge AI |
|---|---|---|
| person, median inference | 73.14 ms | 53.76 ms (1.36x faster) |
| person, working memory | 82308 B arena | 41152 B activations |
| person, flash image | 410192 B | 320980 B |
| sine, median cycles | 3338 | 2992 |

Outputs are close but not identical: up to 2 LSB from TFLM on the person model
([59, -59] vs [57, -57] on the no-person image), up to 1 LSB on sine. ST's
runtime is a precompiled library, so only the application code is -O2. ST's
library and generated code are not in this repository; `host/run_stai.py`
generates them from a local X-CUBE-AI install.

## Live demo
![Board scores on a recorded video](docs/figures/live_demo.gif)

The GIF shows the board classifying a **recorded video** played in real time, not
a webcam (20 s excerpt, 4.5 FPS playback; `results/video_demo.csv` logs the whole
run: 223 frames sent, 223 results). It includes misses: people who are in view are
sometimes scored "no person".
Video: `people-detection.mp4` from
[intel-iot-devkit/sample-videos](https://github.com/intel-iot-devkit/sample-videos),
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/); cropped, resized,
excerpted and annotated here.

```sh
host/.venv/bin/python host/live_demo.py --video people-detection.mp4 --record /tmp/demo.mp4 --log /tmp/demo.csv
```

### What detection looks like
Four frames from the same run, picked to show both successes and a failure; the
small inset is the 96x96 image the board received.

![Detection examples: three correct results and one miss](docs/figures/detection_examples.png)

### Webcam run
The laptop sends 96x96 grayscale webcam frames over the ST-LINK serial port at
2 Mbaud; the board returns the scores and lights green (person) or red.
300 s run, 1484 frames, 1484 results, no errors, 4.95 FPS
(`results/live_latency.csv`):

| stage | median | p95 |
|---|---|---|
| frame transfer (measured on the board) | 79.52 ms | 80.25 ms |
| inference | 73.13 ms | 73.13 ms |
| rest of round trip | 1.81 ms | 2.32 ms |
| round trip | 154.45 ms | 155.38 ms |
| camera capture and resize (host, not in round trip) | 2.08 ms | 2.38 ms |

With every 10th frame deliberately corrupted or truncated, all 25 damaged frames
were rejected, the other 232 succeeded (`results/live_inject.summary.csv`).
The transfer takes longer than 2 Mbaud line rate would suggest (about 46 ms for
a frame) because the bytes arrive in bursts: timing every byte on the board shows
about 576 pauses per frame, one per 16 bytes, adding up to 39 ms
(`results/uart_gaps.csv`). This points to the ST-LINK's USB to serial bridge.

```sh
scripts/flash_c.sh live
host/.venv/bin/python host/live_demo.py        # q quits
```

## Our own person detector
![New model on the recorded video](docs/figures/own_model_demo.gif)

Trained on 100,000 COCO images, int8, then every one of 5,000 held-out images was
run on the board:

| on the NUCLEO | accuracy | inference |
|---|---|---|
| stock model, TFLite Micro + CMSIS-NN | 78.3 % | 73.1 ms |
| **our small model, ST Edge AI** | **83.4 %** | **65.1 ms** |
| our larger model, ST Edge AI | 84.2 % | 76.5 ms |
| our small model, ExecuTorch (Arm Cortex-M backend, beta) | 83.6 % | 110.0 ms |

It is not better on every frame. Method, caveats and the problems hit along the
way: [docs/OWN_MODEL.md](docs/OWN_MODEL.md). Footage: Intel sample video, CC BY 4.0
(credit above).

## C vs Rust

Median cycles; outputs verified before timing:

| kernel | C -O3 | C -O3 -funroll-loops | Rust indexed | Rust iterator |
|---|---|---|---|---|
| int8 matmul 64x64 | 953239 | 641808 | 543605 | 736564 |
| Q15 FIR, 64 taps | 55583 | 41903 | 93582 | 38577 |
| float FFT, 256 | 30228 | 25425 | 30125 | not built |

Rust is `opt-level=3`, fat LTO. The differences mostly follow loop unrolling
(GCC vs LLVM defaults) and bounds checks, not the language as such. No winner
is claimed. Details and disassembly notes: [docs/C_VS_RUST.md](docs/C_VS_RUST.md).

![C vs Rust](docs/figures/c_vs_rust.png)

## Real-time OS (Zephyr)
The detector as Zephyr threads: identical scores on all 5,000 images at 65.4 ms.
A 1 ms control thread misses no periods while detection runs when it has the
higher priority (worst 4.4 µs late), and 33 % of them when it does not (worst
65 ms). Details: [docs/ZEPHYR.md](docs/ZEPHYR.md).

## Go (TinyGo)
The same kernels in Go, on a board definition added for the F767ZI. With the FPU
enabled: matmul 559840, FIR 42369, FFT 34809 cycles, outputs verified. Out of the
box TinyGo uses software float here, which makes the FFT about 22 times slower.
Details: [docs/GO.md](docs/GO.md).

## Rust firmware

Embassy firmware with LEDs, button, RNG, die temperature and the serial
protocol ([docs/PROTOCOL.md](docs/PROTOCOL.md)). Passes 12 of 12 protocol
checks including 500 of 500 pings (`results/protocol_rust.csv`).

## Limitations
- Live demo: frame rate is limited by the serial transfer plus inference
  (stop and wait).
  Green/red LEDs checked by eye on the recorded-video demo (2026-12-05).
- Person model: TensorFlow 2.21.0 and tflite-runtime 2.14.0 reject it, so the
  desktop check uses a laptop build of TensorFlow Lite Micro (reference kernels,
  `host/desktop_tflm/compare.py`): identical scores to the board on all 5,000
  test images (`results/desktop_vs_board_person.csv`).
- Ethernet dashboard: not built (no cable); status is served over serial.
- Rust LEDs were checked by eye (not logged); button presses are logged in
  `results/phase5_button.txt`.

## Reproduce
Tools first: [docs/TOOLCHAIN.md](docs/TOOLCHAIN.md). Board on its ST-LINK USB.

```sh
git clone <url> nucleo-f767-edge-ml && cd nucleo-f767-edge-ml
scripts/setup.sh        # submodules, Python venv, TFLM source trees
scripts/test.sh         # host tests, no board needed

host/.venv/bin/python host/run_bench.py --fresh   # TFLM matrix
host/.venv/bin/python host/plot_bench.py
host/.venv/bin/python host/run_stai.py            # needs X-CUBE-AI 10.2.0
host/.venv/bin/python host/run_kernels.py         # C vs Rust
host/.venv/bin/python host/plot_kernels.py
scripts/flash_rust.sh                             # Rust firmware
host/.venv/bin/python host/test_board.py --name rust
scripts/flash_c.sh live && host/.venv/bin/python host/live_demo.py --headless --seconds 300
scripts/flash_c.sh bringup                        # C bring-up self-test
```

The run scripts overwrite `results/` and flash the board's internal flash.

## Licences
Project code: MIT ([LICENSE](LICENSE)).

| Third party | Licence |
|---|---|
| Demo GIF footage (Intel IoT DevKit sample videos) | CC BY 4.0 |
| COCO images and annotations (training and test; not included) | see cocodataset.org terms |
| ExecuTorch (built locally, not included) | BSD-3-Clause |
| STM32F7 HAL (submodule) | BSD-3-Clause |
| CMSIS core and device headers, CMSIS-NN | Apache-2.0 |
| TensorFlow Lite Micro, models and test images (`models/`) | Apache-2.0 |
| ST Edge AI runtime and generated code (not included) | ST SLA, from your own install |
| Rust crates (Embassy, cortex-m, defmt and others) | MIT and/or Apache-2.0, see each crate |
