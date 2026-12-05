#!/usr/bin/env python3
"""Zephyr app: how late does the 1 ms control thread wake while the detector runs?

Three cases: no frames; frames back to back with the control thread above the
inference thread; the same with it below. Writes results/zephyr_realtime.csv.
"""
import csv
import pathlib
import struct
import subprocess
import time

import numpy as np
import serial

import protocol as p
from monitor import CHIP, find_port

ROOT = pathlib.Path(__file__).resolve().parent.parent
RT = "<IIIIQ"       # control_above, periods, missed, max_late_cycles, sum_late_cycles
SECONDS = 60


def main():
    frame = np.load(pathlib.Path.home() / "nucleo-ml-data/test.npz")["x"][0].tobytes()
    rows = []
    with serial.Serial(find_port(), 2000000, timeout=0.01) as ser:
        subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
        time.sleep(1.5)
        link = p.Link(ser)
        assert link.request(p.PING, b"hello", p.PONG) == b"hello"
        for case, mode, busy in [("idle", 0, False), ("busy, control above inference", 0, True),
                                 ("busy, control below inference", 1, True)]:
            link.request(p.STATS_REQ, bytes([mode]), p.STATS)       # set mode, zero counters
            frames, end = 0, time.monotonic() + SECONDS
            while time.monotonic() < end:
                if not busy:
                    time.sleep(0.1)
                    continue
                ser.write(p.encode(p.FRAME, frame))
                msg = link.receive(timeout=1.0)
                assert msg and msg[0] == p.RESULT, f"no result: {msg}"
                frames += 1
            above, periods, missed, worst, total = struct.unpack(
                RT, link.request(p.STATS_REQ, bytes([mode]), p.STATS))
            assert above == (mode == 0)
            wakes = periods - missed
            rows.append(dict(case=case, seconds=SECONDS, frames=frames, periods=periods,
                             missed=missed, missed_percent=round(100 * missed / periods, 2),
                             mean_late_us=round(total / wakes / 216, 2),
                             max_late_us=round(worst / 216, 2)))
            print(rows[-1], flush=True)
    with (ROOT / "results/zephyr_realtime.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, rows[0].keys())
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
