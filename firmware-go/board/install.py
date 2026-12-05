#!/usr/bin/env python3
"""Add the NUCLEO-F767ZI to a TinyGo 0.45.0 installation (TinyGo has no F767 board).

Usage: install.py [TINYGOROOT]. Writes new files, derived from TinyGo's own F7x2
support, and adds one build tag to two SPI files. Safe to run twice.
"""
import json
import pathlib
import sys

ROOT = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else
                    pathlib.Path.home() / ".local/opt/tinygo")
SRC = ROOT / "src"


def derive(old, new, replacements):
    text = (SRC / old).read_text()
    for a, b in replacements:
        if a not in text:
            raise SystemExit(f"{old}: expected text not found: {a!r}")
        text = text.replace(a, b)
    (SRC / new).write_text(text)


derive("machine/board_nucleof722ze.go", "machine/board_nucleof767zi.go",
       [("nucleof722ze", "nucleof767zi")])
derive("machine/machine_stm32f7x2.go", "machine/machine_stm32f7x7.go", [
    ("stm32f7x2", "stm32f7x7"),
    ("APB1_TIM_FREQ = 54e6  // 54MHz", "APB1_TIM_FREQ = 108e6 // 108MHz"),
    ("clock = CPUFrequency() / 8 // APB1 Frequency", "clock = CPUFrequency() / 4 // APB1 Frequency"),
    ("return clock / baudRate", "return (clock + baudRate/2) / baudRate"),
])
derive("machine/machine_stm32f7_pll_216mhz.go", "machine/machine_stm32f7x7_pll.go",
       [("stm32f7x2", "stm32f7x7")])
derive("runtime/runtime_stm32f7x2.go", "runtime/runtime_stm32f7x7.go", [
    ("stm32f7x2", "stm32f7x7"),
    # The Nucleo gets 8 MHz from the ST-LINK, not a crystal: bypass the oscillator.
    ("stm32.RCC.CR.SetBits(stm32.RCC_CR_HSEON)",
     "stm32.RCC.CR.SetBits(stm32.RCC_CR_HSEBYP)\n\tstm32.RCC.CR.SetBits(stm32.RCC_CR_HSEON)"),
    # 216 MHz needs over-drive.
    ("\t// Set flash wait states (min 7 latency units) based on clock\n",
     "\t// Over-drive: enable, wait, switch, wait.\n"
     "\tstm32.PWR.CR1.SetBits(1 << 16)\n\tfor !stm32.PWR.CSR1.HasBits(1 << 16) {\n\t}\n"
     "\tstm32.PWR.CR1.SetBits(1 << 17)\n\tfor !stm32.PWR.CSR1.HasBits(1 << 17) {\n\t}\n\n"
     "\t// Set flash wait states (min 7 latency units) based on clock\n"),
    # APB1 = HCLK/4 (54 MHz), as in the C and Rust firmware.
    ("stm32.RCC.CFGR.ReplaceBits(0x1800, stm32.RCC_CFGR_PPRE1_Msk, 0)",
     "stm32.RCC.CFGR.ReplaceBits(0x1400, stm32.RCC_CFGR_PPRE1_Msk, 0)"),
])
for name in ("machine/machine_stm32_spi.go", "machine/spi_tx.go"):
    text = (SRC / name).read_text()
    if "!stm32f7x7" not in text:
        (SRC / name).write_text(text.replace("!stm32f7x2", "!stm32f7x2 && !stm32f7x7", 1))

(ROOT / "targets/stm32f767zi.ld").write_text("""
MEMORY
{
    FLASH_TEXT (rw) : ORIGIN = 0x08000000, LENGTH = 2048K
    RAM (xrw)       : ORIGIN = 0x20000000, LENGTH = 128K /* DTCM only */
}

_stack_size = 4K;

INCLUDE "targets/arm.ld"
""")
target = {"inherits": ["stm32f7"], "build-tags": ["nucleof767zi", "stm32f767", "stm32f7x7"],
          "serial": "uart", "linkerscript": "targets/stm32f767zi.ld",
          "extra-files": ["src/device/stm32/stm32f767.s"], "flash-method": "openocd",
          "openocd-interface": "stlink-v2-1", "openocd-target": "stm32f7x"}
(ROOT / "targets/nucleo-f767zi.json").write_text(json.dumps(target, indent=2) + "\n")

# Same board with the FPU used for float math (soft-float calling convention).
features = json.loads((ROOT / "targets/cortex-m7.json").read_text())["features"]
for f in ("fpregs", "fp-armv8d16", "fp-armv8d16sp", "vfp4d16", "vfp4d16sp", "vfp3d16",
          "vfp3d16sp", "vfp2", "vfp2sp", "fp64"):
    features = features.replace(f"-{f},", f"+{f},")
features = features.replace("+soft-float,", "-soft-float,")
fpu = {"inherits": ["nucleo-f767zi"], "features": features, "cflags": ["-mfloat-abi=softfp",
       "-mfpu=fpv5-d16"]}
(ROOT / "targets/nucleo-f767zi-fpu.json").write_text(json.dumps(fpu, indent=2) + "\n")
print("added nucleo-f767zi and nucleo-f767zi-fpu to", ROOT)
