#!/usr/bin/env python3
"""Phase 4: time ST Edge AI generated code; writes results/bench_stai.csv.

Needs a local X-CUBE-AI pack (see docs/TOOLCHAIN.md). Matrix: both caches on
or off, activations in DTCM or AXI SRAM, application code at -O2. The ST
runtime is a precompiled library, so -Os would not apply to its kernels.
"""
import csv

from monitor import CHIP, find_port
from run_bench import ROOT, capture, sh

FIELDS = ["model", "kernels", "icache", "dcache", "opt_level", "arena_location",
          "arena_used_bytes", "flash_bytes", "cycles_min", "cycles_median",
          "cycles_max", "ms_median", "runs", "git"]


def outputs(lines):
    return {(f[1], int(f[2])): [int(v) for v in f[3:]]
            for f in (x.split(",") for x in lines) if f[0] == "OUT"}


def main():
    port, rows = find_port(), []
    logs = ROOT / "results" / "stai_logs"
    logs.mkdir(parents=True, exist_ok=True)
    tflm = {}
    for model in ("sine", "person"):
        log = ROOT / "results" / "bench_logs" / f"{model}_cmsis_nn_on_on_O2_dtcm.txt"
        tflm.update(outputs(log.read_text().splitlines()))
    for model in ("sine", "person"):
        for cache in ("ON", "OFF"):
            for arena in ("dtcm", "axi"):
                name = f"{model}_{cache.lower()}_{arena}"
                print("==", name, flush=True)
                build = ROOT / "firmware-c" / "build" / "stai"
                with (ROOT / "results" / "bench_build.log").open("w") as log:
                    sh(["cmake", "-S", ROOT / "firmware-c", "-B", build, "-G", "Ninja",
                        f"-DCMAKE_TOOLCHAIN_FILE={ROOT}/firmware-c/cmake/arm-none-eabi.cmake",
                        "-DOPT_LEVEL=-O2", f"-DENABLE_ICACHE={cache}",
                        f"-DENABLE_DCACHE={cache}", f"-DARENA={arena}"], log)
                    sh(["cmake", "--build", build, "--target", f"stai_{model}.elf"], log)
                    sh(["probe-rs", "download", "--connect-under-reset", "--chip", CHIP,
                        "--verify", build / f"stai_{model}.elf"], log)
                lines = capture(port, 180)
                (logs / f"{name}.txt").write_text("\n".join(lines) + "\n")
                row = dict(zip(FIELDS, next(x for x in lines
                                            if x.startswith("CSV,")).split(",")[1:]))
                got = outputs(lines)
                row["max_output_diff_vs_tflm"] = max(
                    abs(a - b) for k, v in got.items() for a, b in zip(v, tflm[k]))
                rows.append(row)
                print(f"   {row['ms_median']} ms, arena {row['arena_used_bytes']}, "
                      f"max diff vs TFLM {row['max_output_diff_vs_tflm']}", flush=True)
    path = ROOT / "results" / "bench_stai.csv"
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)
    print("written", path)


if __name__ == "__main__":
    main()
