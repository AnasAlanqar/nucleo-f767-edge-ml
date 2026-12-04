# Toolchain (pinned)

Host used: Ubuntu 22.04.5, x86_64.

| Tool | Version | Source |
|---|---|---|
| Arm GNU Toolchain | 13.3.Rel1 (gcc 13.3.1 20240614) | developer.arm.com tarball in `~/.local/opt`; override with `ARM_TOOLCHAIN_DIR` |
| probe-rs | 0.32.0 | GitHub release installer, `~/.cargo/bin` |
| CMake / Ninja | 3.22.1 / 1.13.0 | |
| Python | 3.10.12 | packages pinned in `host/requirements.txt` |
| STM32CubeF7 | v1.17.4 (HAL `e1446fa`, CMSIS device `2352e88`) | git submodule |
| Rust | 1.95.0, target `thumbv7em-none-eabihf` | rustup (`firmware-rust/rust-toolchain.toml`) |
| ST-LINK firmware | V2J46 (not modified) | on board |

## Install (user level)

```sh
mkdir -p ~/.local/opt && cd ~/.local/opt
B=https://developer.arm.com/-/media/Files/downloads/gnu/13.3.rel1/binrel
F=arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi.tar.xz
curl -LO $B/$F && curl -LO $B/$F.sha256asc && sha256sum -c $F.sha256asc && tar xf $F
curl -LsSf https://github.com/probe-rs/probe-rs/releases/download/v0.32.0/probe-rs-tools-installer.sh | sh
rustup target add thumbv7em-none-eabihf
```

Serial access needs membership of `dialout`; the probe needs ST-LINK udev rules.

## Licences of vendored code
STM32F7 HAL: BSD-3-Clause. CMSIS: Apache-2.0. See the submodule's licence files.
TensorFlow Lite Micro `c30ea54c` (submodule) and CMSIS-NN `773c0ca`: Apache-2.0.
Rust crates are pinned in `firmware-rust/Cargo.toml` and `Cargo.lock`.

Optional (phase 4): X-CUBE-AI 10.2.0 pack (ST Edge AI Core 2.2.0), installed with
STM32CubeMX; default path `~/STM32Cube/Repository/Packs/...`, override with
`-DXCUBEAI_DIR`. Subject to ST's licence.
