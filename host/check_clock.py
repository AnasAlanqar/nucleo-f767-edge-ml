#!/usr/bin/env python3
"""Measure the board's millisecond tick against the laptop clock.

Needs the bringup firmware, which prints "TICK ms=N" every ~2 s. N is driven
from HCLK, so 1000 ticks per host second means HCLK is nominal. No debugger is
attached, so the core is never disturbed.
"""
import argparse
import csv
import pathlib
import re
import time

import numpy as np
import serial

from monitor import find_port

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--seconds", type=float, default=240)
    ap.add_argument("--port", default=find_port())
    args = ap.parse_args()

    rows = []
    with serial.Serial(args.port, 921600, timeout=3) as ser:
        ser.reset_input_buffer()
        time.sleep(0.5)
        ser.reset_input_buffer()
        ser.readline()                      # possibly partial
        start = time.monotonic()
        while time.monotonic() - start < args.seconds:
            line = ser.readline()
            now = time.monotonic() - start
            m = re.match(rb"TICK ms=(\d+)", line)
            if m:
                rows.append((now, int(m.group(1))))
    if len(rows) < 10:
        raise SystemExit("too few TICK lines: is the bringup firmware running?")

    t, tick = np.array(rows).T
    (slope, _), cov = np.polyfit(t, tick, 1, cov=True)
    path = ROOT / "results/clock_check.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["host_s", "board_ms"])
        w.writerows((f"{a:.6f}", int(b)) for a, b in rows)
    print(f"samples={len(rows)} ticks_per_s={slope:.4f} "
          f"offset_ppm={(slope / 1000 - 1) * 1e6:+.0f} stderr_ppm={np.sqrt(cov[0, 0]) * 1000:.0f}")
    print(f"written {path}")


if __name__ == "__main__":
    main()
