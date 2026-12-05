#!/usr/bin/env bash
# Build (and with "flash", program) the Zephyr app. Zephyr 4.5.0 workspace in ~/zephyr-ws.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
WS=${ZEPHYR_WS:-$HOME/zephyr-ws}
export PATH="$WS/.venv/bin:$PATH" ZEPHYR_BASE="$WS/zephyr"
export ZEPHYR_TOOLCHAIN_VARIANT=gnuarmemb
export GNUARMEMB_TOOLCHAIN_PATH=${ARM_TOOLCHAIN_DIR:-$HOME/.local/opt/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi}
cd "$WS"
west build -b nucleo_f767zi -d "$ROOT/firmware-zephyr/build" "$ROOT/firmware-zephyr"
if [ "${1:-}" = flash ]; then
    probe-rs download --connect-under-reset --chip STM32F767ZITx --verify "$ROOT/firmware-zephyr/build/zephyr/zephyr.elf"
    probe-rs reset --connect-under-reset --chip STM32F767ZITx
fi
