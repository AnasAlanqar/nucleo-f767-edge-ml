#!/usr/bin/env bash
# Build and flash a C firmware target. Usage: scripts/flash_c.sh [target] [cmake args...]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
TARGET=${1:-bringup}; shift || true
BUILD=${BUILD_DIR:-$ROOT/firmware-c/build}
cmake -S "$ROOT/firmware-c" -B "$BUILD" -G Ninja \
      -DCMAKE_TOOLCHAIN_FILE="$ROOT/firmware-c/cmake/arm-none-eabi.cmake" "$@"
cmake --build "$BUILD" --target "$TARGET.elf"
probe-rs download --connect-under-reset --chip STM32F767ZITx --verify "$BUILD/$TARGET.elf"
probe-rs reset --connect-under-reset --chip STM32F767ZITx
