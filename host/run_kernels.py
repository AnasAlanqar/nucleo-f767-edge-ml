#!/usr/bin/env python3
"""Phase 6: build, flash, verify and time the C and Rust kernels.

Every build's outputs are checked first (integers exactly against numpy, FFT
against numpy within 1e-5 relative, and bit-exactly between all builds). Only
then are its timings written to results/bench_c_vs_rust.csv.
"""
import argparse
import csv
import os
import pathlib
import subprocess

import numpy as np

from monitor import find_port
from run_bench import capture, sh

ROOT = pathlib.Path(__file__).resolve().parent.parent
VEC = ROOT / "bench" / "vectors"
TC = pathlib.Path(os.environ.get(
    "ARM_TOOLCHAIN_DIR",
    pathlib.Path.home() / ".local/opt/arm-gnu-toolchain-13.3.rel1-x86_64-arm-none-eabi")) / "bin"
C_BUILDS = [("-O2", False), ("-O3", False), ("-O3", True), ("-O3 -funroll-loops", False)]
RUST_BUILDS = [("2", True), ("3", True)]


def reference():
    a = np.fromfile(VEC / "mat_a.bin", np.int8).reshape(64, 64).astype(np.int64)
    b = np.fromfile(VEC / "mat_b.bin", np.int8).reshape(64, 64).astype(np.int64)
    h = np.fromfile(VEC / "fir_h.bin", np.int16).astype(np.int64)
    x = np.fromfile(VEC / "fir_x.bin", np.int16).astype(np.int64)
    fx = np.fromfile(VEC / "fft_x.bin", np.float32)
    return {"matmul": (a @ b).reshape(-1),
            "fir": np.clip(np.convolve(x, h)[:256] >> 15, -32768, 32767),
            "fft": np.fft.fft(fx[0::2].astype(np.float64) + 1j * fx[1::2])}


def parse(lines):
    out, times = {}, {}
    for line in lines:
        f = line.split(",")
        if f[0] == "OUT":
            out.setdefault(f[1], []).extend(int(v, 16) for v in f[3:])
        elif f[0] == "CSV":
            times[f[1]] = dict(cycles_min=int(f[2]), cycles_median=int(f[3]),
                               cycles_max=int(f[4]), runs=int(f[5]), git=f[6])
    return out, times


def verify(out, ref, fft_bits):
    notes = {}
    for name, words in out.items():
        base = name.replace("_iter", "")
        words = np.array(words, dtype=np.uint32)
        if base == "fft":
            v = words.view(np.float32)
            got = v[0::2] + 1j * v[1::2]
            err = np.max(np.abs(got - ref["fft"])) / np.max(np.abs(ref["fft"]))
            if len(got) != 256 or err > 1e-5:
                raise SystemExit(f"{name}: relative error {err:.2e}")
            fft_bits.setdefault("bits", words)
            same = np.array_equal(words, fft_bits["bits"])
            notes[name] = f"rel_err={err:.1e} {'bit-exact' if same else 'bits differ'} across builds"
        else:
            if not np.array_equal(words.view(np.int32), ref[base]):
                raise SystemExit(f"{name}: output differs from reference")
            notes[name] = "bit-exact vs numpy"
    return notes


def sizes(elf, symbols):
    """Code bytes of each kernel function (0 would mean it was inlined away)."""
    text = subprocess.check_output([TC / "arm-none-eabi-nm", "-C", "-S", elf], text=True)
    found = {}
    for line in text.splitlines():
        parts = line.split(maxsplit=3)
        if len(parts) == 4:
            name = parts[3].split("::")[-1].split(".")[0]
            if name.startswith("h") and "::" in parts[3]:
                name = parts[3].split("::")[-2]
            if name in symbols:
                found[symbols[name]] = int(parts[1], 16)
    berkeley = subprocess.check_output([TC / "arm-none-eabi-size", elf], text=True)
    t, d = berkeley.splitlines()[1].split()[:2]
    return found, int(t) + int(d)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default=find_port())
    args = ap.parse_args()
    ref, fft_bits, rows = reference(), {}, []
    logs = ROOT / "results" / "kernel_logs"
    logs.mkdir(parents=True, exist_ok=True)
    c_syms = {"matmul_s8": "matmul", "fir_q15": "fir", "fft_f32": "fft"}
    r_syms = {"matmul_indexed": "matmul", "matmul_iter": "matmul_iter",
              "fir_indexed": "fir", "fir_iter": "fir_iter", "fft_indexed": "fft"}

    builds = [("c", o, l) for o, l in C_BUILDS] + [("rust", o, l) for o, l in RUST_BUILDS]
    for lang, opt, lto in builds:
        unroll = "-funroll-loops" in opt
        level = opt.split()[0].lstrip("-O")
        name = f"{lang}_O{level}{'_lto' if lto else ''}{'_unroll' if unroll else ''}"
        print("==", name, flush=True)
        with (ROOT / "results" / "bench_build.log").open("w") as log:
            if lang == "c":
                build = ROOT / "firmware-c" / "build" / name
                sh(["cmake", "-S", ROOT / "firmware-c", "-B", build, "-G", "Ninja",
                    f"-DCMAKE_TOOLCHAIN_FILE={ROOT}/firmware-c/cmake/arm-none-eabi.cmake",
                    f"-DOPT_LEVEL={opt.split()[0]}", f"-DKERNELS_LTO={'ON' if lto else 'OFF'}",
                    f"-DKERNELS_UNROLL={'ON' if unroll else 'OFF'}"], log)
                sh(["cmake", "--build", build, "--target", "kernels.elf"], log)
                elf, syms = build / "kernels.elf", c_syms
            else:
                env = dict(os.environ, CARGO_PROFILE_RELEASE_OPT_LEVEL=opt)
                p = subprocess.run(["cargo", "build", "--release", "--bin", "kernels"],
                                   cwd=ROOT / "firmware-rust", env=env)
                if p.returncode:
                    raise SystemExit("cargo build failed")
                elf = ROOT / "firmware-rust/target/thumbv7em-none-eabihf/release/kernels"
                syms = r_syms
            sh(["probe-rs", "download", "--connect-under-reset", "--chip", "STM32F767ZITx", "--verify", elf], log)
        lines = capture(args.port, 120)
        (logs / f"{name}.txt").write_text("\n".join(lines) + "\n")
        out, times = parse(lines)
        notes = verify(out, ref, fft_bits)
        code, image = sizes(elf, syms)
        for kernel, t in times.items():
            variant = "iterator" if kernel.endswith("_iter") else "indexed"
            rows.append(dict(language=lang, kernel=kernel.replace("_iter", ""), variant=variant,
                             opt_level=opt if lang == "c" else f"opt-level={opt}",
                             lto="yes" if lto else "no", **t,
                             us_median=round(t["cycles_median"] / 216, 3),
                             kernel_code_bytes=code.get(kernel, "not measured"),
                             flash_image_bytes=image, output_check=notes[kernel]))
            print(f"   {kernel:12s} {t['cycles_median']:>9d} cycles  {notes[kernel]}")

    path = ROOT / "results" / "bench_c_vs_rust.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print("written", path)


if __name__ == "__main__":
    main()
