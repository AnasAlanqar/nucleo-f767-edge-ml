#!/usr/bin/env bash
# Fetch pinned vendor code and create the host venv. Tools: docs/TOOLCHAIN.md.
set -euo pipefail
cd "$(dirname "$0")/.."
git submodule update --init --depth 1 firmware-c/third_party/STM32CubeF7
git -C firmware-c/third_party/STM32CubeF7 submodule update --init --depth 1 \
    Drivers/STM32F7xx_HAL_Driver Drivers/CMSIS/Device/ST/STM32F7xx
git submodule update --init --depth 1 firmware-c/third_party/tflite-micro
python3 -m venv host/.venv
host/.venv/bin/pip install -r host/requirements.txt
scripts/gen_tflm.sh
