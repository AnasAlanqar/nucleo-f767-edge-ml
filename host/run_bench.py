#!/usr/bin/env python3
"""Build, flash and measure every TFLM configuration on the board.

Appends one row per configuration to results/bench_tflm.csv. Configurations
already in the file are skipped, so an interrupted run can be resumed; use
--fresh to start again. Raw serial logs go to results/bench_logs/.
"""
import argparse
import csv
import itertools
import pathlib
import subprocess
import sys
import time

import serial

from monitor import CHIP, find_port

ROOT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
FIELDS = ["model", "kernels", "icache", "dcache", "opt_level", "arena_location",
          "arena_used_bytes", "flash_bytes", "cycles_min", "cycles_median",
          "cycles_max", "ms_median", "runs", "git"]
EXTRA = ["max_output_diff_vs_desktop", "outputs_vs_reference_kernels"]
KEY = FIELDS[:6]
MATRIX = dict(model=["sine", "person"], kernels=["reference", "cmsis_nn"],
              icache=["off", "on"], dcache=["off", "on"], opt=["-O2", "-Os"],
              arena=["dtcm", "axi"])


def sh(cmd, log):
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    log.write(p.stdout)
    if p.returncode:
        raise SystemExit(f"command failed: {' '.join(map(str, cmd))}\n{p.stdout[-3000:]}")


def build_and_flash(c, runs, log):
    build = ROOT / "firmware-c" / "build" / f"bench_{c['kernels']}{c['opt']}"
    on = {"on": "ON", "off": "OFF"}
    sh(["cmake", "-S", ROOT / "firmware-c", "-B", build, "-G", "Ninja",
        f"-DCMAKE_TOOLCHAIN_FILE={ROOT}/firmware-c/cmake/arm-none-eabi.cmake",
        f"-DTFLM_KERNELS={c['kernels']}", f"-DOPT_LEVEL={c['opt']}",
        f"-DENABLE_ICACHE={on[c['icache']]}", f"-DENABLE_DCACHE={on[c['dcache']]}",
        f"-DARENA={c['arena']}", f"-DBENCH_RUNS={runs}"], log)
    sh(["cmake", "--build", build, "--target", f"bench_{c['model']}.elf"], log)
    sh(["probe-rs", "download", "--connect-under-reset", "--chip", CHIP, "--verify",
        build / f"bench_{c['model']}.elf"], log)


def capture(port, timeout):
    """Reset the board and return the lines from the boot marker to DONE."""
    with serial.Serial(port, 921600, timeout=0.2) as ser:
        end = time.monotonic() + 1.0
        while time.monotonic() < end:           # drop stale ST-LINK buffer
            ser.read(4096)
        subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
        lines, pending, started = [], b"", False
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            pending += ser.read(ser.in_waiting or 1)
            while b"\n" in pending:
                raw, pending = pending.split(b"\n", 1)
                line = raw.decode("utf-8", "replace").strip()
                started = started or "=== BOOT" in line
                if not started:
                    continue
                lines.append(line)
                if line.startswith("FATAL"):
                    raise SystemExit("\n".join(lines))
                if line == "DONE":
                    return lines
    raise SystemExit("timeout waiting for DONE:\n" + "\n".join(lines[-20:]))


def load_desktop():
    with (RESULTS / "desktop_reference.csv").open() as f:
        return {(r["model"], int(r["input_index"])): [int(v) for v in r["outputs_int8"].split()]
                for r in csv.DictReader(f)}


def parse(lines):
    outputs, row = {}, None
    for line in lines:
        parts = line.split(",")
        if parts[0] == "OUT":
            outputs[int(parts[2])] = [int(v) for v in parts[3:]]
        elif parts[0] == "CSV":
            row = dict(zip(FIELDS, parts[1:]))
    if row is None or not outputs or len(row) != len(FIELDS):
        raise SystemExit("incomplete output:\n" + "\n".join(lines))
    return outputs, row


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--runs", type=int, default=50)
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--tolerance", type=int, default=1,
                    help="allowed int8 difference from desktop TFLite")
    ap.add_argument("--port", default=find_port())
    args = ap.parse_args()

    out_csv = RESULTS / "bench_tflm.csv"
    logs = RESULTS / "bench_logs"
    logs.mkdir(parents=True, exist_ok=True)
    if args.fresh and out_csv.exists():
        out_csv.unlink()
    done, by_kernel = set(), {}
    if out_csv.exists():
        with out_csv.open() as f:
            done = {tuple(r[k] for k in KEY) for r in csv.DictReader(f)}
    else:
        with out_csv.open("w", newline="") as f:
            csv.writer(f).writerow(FIELDS + EXTRA)
    desktop = load_desktop()

    # "reference" kernels run first and give the on-board baseline outputs.
    configs = [dict(zip(MATRIX, v)) for v in itertools.product(*MATRIX.values())]
    for n, c in enumerate(configs, 1):
        key = (c["model"], c["kernels"], c["icache"], c["dcache"], c["opt"], c["arena"])
        name = "_".join(key).replace("-", "")
        # Outputs of earlier runs, so resumed sweeps still cross-check.
        if key in done:
            outputs, _ = parse((logs / f"{name}.txt").read_text().splitlines())
        else:
            print(f"[{n}/{len(configs)}] {name}", flush=True)
            with (ROOT / "results" / "bench_build.log").open("w") as log:
                build_and_flash(c, args.runs, log)
            lines = capture(args.port, 900)
            (logs / f"{name}.txt").write_text("\n".join(lines) + "\n")
            outputs, row = parse(lines)
            if tuple(row[k] for k in KEY) != key:
                raise SystemExit(f"board reports {row}, expected {key}")

        if c["kernels"] == "reference":
            by_kernel.setdefault(c["model"], outputs)
        same = outputs == by_kernel[c["model"]]

        diffs = [abs(a - b) for i, o in outputs.items() if (c["model"], i) in desktop
                 for a, b in zip(o, desktop[(c["model"], i)])]
        diff = max(diffs) if diffs else None
        if diff is not None and diff > args.tolerance:
            raise SystemExit(f"{name}: differs from desktop by {diff} LSB")
        if c["model"] == "person" and not (outputs[0][1] > outputs[0][0]
                                           and outputs[1][0] > outputs[1][1]):
            raise SystemExit(f"{name}: person / no-person decision wrong: {outputs}")

        if key not in done:
            row["max_output_diff_vs_desktop"] = "not measured" if diff is None else diff
            row["outputs_vs_reference_kernels"] = "identical" if same else "differ"
            with out_csv.open("a", newline="") as f:
                csv.DictWriter(f, FIELDS + EXTRA).writerow(row)
            print(f"    median {row['ms_median']} ms, desktop diff "
                  f"{row['max_output_diff_vs_desktop']}, vs reference "
                  f"{row['outputs_vs_reference_kernels']}", flush=True)
    print("complete:", out_csv)


if __name__ == "__main__":
    sys.exit(main())
