#!/usr/bin/env bash
# Generate the TFLM source trees (reference and CMSIS-NN) from the pinned submodule.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TFLM=$ROOT/firmware-c/third_party/tflite-micro
OUT=$ROOT/firmware-c/third_party/tflm-gen
TC=${ARM_TOOLCHAIN_DIR:-$HOME/.local/opt/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi}
export PATH="$ROOT/host/.venv/bin:$PATH"
BASE="TARGET=cortex_m_generic TARGET_ARCH=cortex-m7+fp TARGET_TOOLCHAIN_ROOT=$TC/bin/"
rm -rf "$OUT"; mkdir -p "$OUT"
cd "$TFLM"
python3 tensorflow/lite/micro/tools/project_generation/create_tflm_tree.py \
    --makefile_options "$BASE" "$OUT/reference"
python3 tensorflow/lite/micro/tools/project_generation/create_tflm_tree.py \
    --makefile_options "$BASE OPTIMIZED_KERNEL_DIR=cmsis_nn" "$OUT/cmsis_nn"
