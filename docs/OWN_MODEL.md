# Training our own person detector

Goal: beat the stock TFLite Micro person detector on the same NUCLEO-F767ZI.

## Data
- COCO 2017, 96x96 grayscale, same centre crop and resize as `host/live_demo.py`
  (`train/prepare_data.py`).
- Label: "person" if one person box covers more than 0.5 % of the crop.
- Train: a seeded sample of 100,000 train2017 images (5,000 held out for
  validation). Test: all 5,000 val2017 images, never used to pick a model or to
  calibrate quantization.

## Model and training
Inverted-residual CNN using only operations with Cortex-M kernels
(`train/train.py`): SGD, 100 epochs, cosine schedule, random flip, scale, shift,
brightness and contrast. Two widths:

| name | width | parameters | multiply-accumulates |
|---|---|---|---|
| personnet | 1.0 | 168,898 | about 8.7 M |
| personnet_small | 0.75 | 112,482 | about 6.8 M |

## Reproduce
```sh
cd train && uv venv .venv-torch && uv pip install -p .venv-torch/bin/python -r requirements.txt
.venv-torch/bin/python prepare_data.py            # about 80 minutes, ~1 GB kept
.venv-torch/bin/python train.py --width 0.75 --out ~/nucleo-ml-data/personnet_small.pt
.venv-torch/bin/python export_onnx.py personnet_small
cd .. && cmake -S firmware-c -B firmware-c/build -DOWN_MODEL=personnet_small
scripts/flash_c.sh live_stai
host/.venv/bin/python train/eval_board.py --out results/accuracy_personnet_small_stai.csv
```
ExecuTorch also needs the v1.5.1 source (see `scripts/build_executorch.sh`), then
`export_executorch.py personnet_small` and target `live_et`.
(`prepare_data.py` needs only numpy and opencv-python-headless.)

## Deployment
Post-training int8 quantization, calibrated on 1,000 training images.
- ST Edge AI Core (X-CUBE-AI 10.2.0): ONNX QDQ from `train/export_onnx.py`,
  firmware `main_live_stai.cc` (target `live_stai`), working memory in DTCM.
- ExecuTorch 1.5.1 Cortex-M backend (beta): `train/export_executorch.py`,
  `scripts/build_executorch.sh`, firmware `main_live_et.cc` (target `live_et`),
  working memory in AXI SRAM.

Pick the model with `-DOWN_MODEL=personnet` or `personnet_small`.

## Results
All 5,000 test images sent to the board, no retries. 216 MHz, caches on, -O2.

| model / runtime | accuracy | person found | false alarm | median ms | flash | file in `results/` |
|---|---|---|---|---|---|---|
| stock person_detect / TFLite Micro + CMSIS-NN | 78.3 % | 73.8 % | 17.5 % | 73.1 | 391 KB | `accuracy_baseline.csv` |
| personnet / ST Edge AI | 84.2 % | 80.3 % | 12.0 % | 76.5 | 268 KB | `accuracy_personnet_stai.csv` |
| personnet / ExecuTorch | 84.2 % | 80.4 % | 12.2 % | 126.8 | 458 KB | `accuracy_personnet_executorch.csv` |
| **personnet_small / ST Edge AI** | **83.4 %** | **78.3 %** | **11.6 %** | **65.1** | **208 KB** | `accuracy_personnet_small_stai.csv` |
| personnet_small / ExecuTorch | 83.6 % | 77.7 % | 10.7 % | 110.0 | 387 KB | `accuracy_personnet_small_executorch.csv` |

Flash is the whole firmware (linker report, KB = 1000 bytes), not the model alone.
Working memory: ST Edge AI 82,304 B of activations (both widths); ExecuTorch
101,376 B planned (personnet).

`personnet_small` with ST Edge AI beats the stock model on accuracy (+5.2 points)
and speed (11 % faster).

### Reading these numbers fairly
- No test image is in the stock model's training split under its published recipe
  (COCO train2014): all 5,000 are from val2014 (`train/check_overlap.py`).
- The test is our own COCO-derived set and labelling rule, not the official
  Visual Wake Words benchmark.
- ExecuTorch vs ST Edge AI is not a clean runtime comparison: different
  quantizers (PT2E vs ONNX Runtime), working memory in AXI SRAM vs DTCM, and the
  ExecuTorch time includes copying a float input and converting to and from int8.
  The Cortex-M backend is marked beta.
- Where ExecuTorch's time goes (personnet_small, instrumented build,
  `results/executorch_breakdown.csv`): of 110.0 ms, 63.6 ms is in CMSIS-NN
  convolution and 35.7 ms in CMSIS-NN depthwise convolution, 10.8 ms is
  everything else. Moving working memory to DTCM saves only 1.8 ms. The kernels
  alone take longer than ST Edge AI's whole inference (65.1 ms).
- The smaller width was chosen for speed after the large model's results.

## On video
All 596 frames of the demo clip through both firmwares
(`results/video_frames_*.csv`, `train/compare_video.py`): the stock model says
"person" on 81 frames, personnet_small (ST) on 109; both on 61. Of 48 frames only
the new model flags, 24 were inspected and all showed a person. The 20 frames only
the stock model flags also show people, mostly cut off at an edge or near the back
wall. The clip has no labels, so this is not an accuracy figure.

![Old and new model on identical frames](figures/old_vs_new.png)

## Pitfall when comparing
A failed flash leaves the previous firmware on the board and the test script runs
happily against it. This happened once (a "result" identical to the other
runtime's gave it away, and was deleted). Check that the flash succeeded.

## Problems hit with ExecuTorch, and fixes
1. The reshape before the linear head pulled in the portable kernel library
   (all operators; flash overflowed by 3 MB). Fix: export the head as a 1x1 conv.
2. The default log hook faulted with an unaligned access, hiding the real error.
   Fix: override `et_pal_emit_log_message`.
3. The setup memory pool was too small (12 KB; 40 KB used).
4. `arm_avgpool_s8` failed at run time because the export did not name the
   target. Fix: `CortexMTargetConfig(CortexM.M7)`.
