#!/usr/bin/env python3
"""Build, flash, verify and time the Go (TinyGo) kernels; same checks as run_kernels.py."""
import argparse
import csv
import os
import pathlib
import shutil
import subprocess

from monitor import CHIP, find_port
from run_bench import capture
from run_kernels import ROOT, VEC, parse, reference, verify

TINYGO = pathlib.Path(os.environ.get("TINYGOROOT", pathlib.Path.home() / ".local/opt/tinygo"))
GOBIN = pathlib.Path.home() / ".local/opt/go/bin"
BUILDS = [(target, opt, nobounds)
          for target in ("nucleo-f767zi", "nucleo-f767zi-fpu")
          for opt, nobounds in (("2", False), ("z", False), ("2", True))]
KERNELS = {"main.matmulS8": "matmul", "main.firQ15": "fir", "main.fftF32": "fft"}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    src = ROOT / "firmware-go" / "kernels"
    for f in VEC.glob("*.bin"):
        shutil.copy(f, src)
    env = dict(os.environ, PATH=f"{GOBIN}:{TINYGO}/bin:{os.environ['PATH']}")
    git = subprocess.check_output(["git", "describe", "--always", "--dirty"], cwd=ROOT,
                                  text=True).strip()
    # The Rust log fixes the FFT bit pattern, so Go is compared with C and Rust too.
    fft_bits = {}
    verify(parse((ROOT / "results/kernel_logs/c_O2.txt").read_text().splitlines())[0],
           reference(), fft_bits)
    rows = []
    for target, opt, nobounds in BUILDS:
        fpu = target.endswith("fpu")
        name = f"go_{'fpu' if fpu else 'softfloat'}_O{opt}{'_nobounds' if nobounds else ''}"
        print("==", name, flush=True)
        elf = ROOT / "firmware-go" / "build" / f"{name}.elf"
        elf.parent.mkdir(exist_ok=True)
        subprocess.run([TINYGO / "bin/tinygo", "build", f"-target={target}", f"-opt={opt}",
                        *(["-nobounds"] if nobounds else []),
                        f"-ldflags=-X main.gitHash={git}", "-o", elf, "."],
                       cwd=src, env=env, check=True)
        subprocess.run(["probe-rs", "download", "--connect-under-reset", "--chip", CHIP,
                        "--verify", elf], check=True, capture_output=True)
        lines = capture(find_port(), 180)
        (ROOT / "results/kernel_logs" / f"{name}.txt").write_text("\n".join(lines) + "\n")
        out, times = parse(lines)
        notes = verify(out, reference(), fft_bits)
        assert set(times) == set(KERNELS.values()) == set(notes)
        sizes = {}
        for line in subprocess.check_output(["llvm-nm-14" if shutil.which("llvm-nm-14") else
                                             str(pathlib.Path.home() / ".local/opt/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi/bin/arm-none-eabi-nm"),
                                             "-S", elf], text=True).splitlines():
            p = line.split()
            if len(p) == 4 and p[3] in KERNELS:
                sizes[KERNELS[p[3]]] = int(p[1], 16)
        for kernel, t in times.items():
            rows.append(dict(float_math="fpu" if fpu else "software", kernel=kernel,
                             opt=opt, bounds_checks="off" if nobounds else "on", **t,
                             us_median=round(t["cycles_median"] / 216, 3),
                             kernel_code_bytes=sizes.get(kernel, ""), output_check=notes[kernel]))
            print(f"   {kernel:7s} {t['cycles_median']:>9d} cycles  {notes[kernel]}")
    with (ROOT / "results/bench_go.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
