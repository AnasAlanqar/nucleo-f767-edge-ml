#!/usr/bin/env bash
# Build and flash a Rust firmware binary. Usage: scripts/flash_rust.sh [bin]
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BIN=${1:-nucleo-rs}
cd "$ROOT/firmware-rust"
cargo build --release --bin "$BIN"
ELF="target/thumbv7em-none-eabihf/release/$BIN"
probe-rs download --connect-under-reset --chip STM32F767ZITx --verify "$ELF"
probe-rs reset --connect-under-reset --chip STM32F767ZITx
