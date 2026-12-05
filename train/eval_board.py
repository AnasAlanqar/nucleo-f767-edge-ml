#!/usr/bin/env python3
"""Send the labelled test images to the live firmware and score the answers."""
import argparse
import csv
import pathlib
import struct
import subprocess
import sys
import time

import numpy as np
import serial

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "host"))
import protocol as p                    # noqa: E402
from monitor import CHIP, find_port     # noqa: E402

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--data", default=str(pathlib.Path.home() / "nucleo-ml-data" / "test.npz"))
ap.add_argument("--out", required=True)
args = ap.parse_args()
d = np.load(args.data)
rows, retries = [], 0
with serial.Serial(find_port(), 2000000, timeout=0.01) as ser:
    subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
    time.sleep(1.5)
    link = p.Link(ser)
    assert link.request(p.PING, b"hello", p.PONG) == b"hello", "live firmware not responding"
    for n, (img, label, name) in enumerate(zip(d["x"], d["y"], d["name"])):
        for attempt in range(3):
            link.queue.clear()
            link.decoder.buf.clear()
            ser.reset_input_buffer()
            ser.write(p.encode(p.FRAME, img.tobytes()))
            msg = link.receive(timeout=0.5)
            if msg and msg[0] == p.RESULT:
                break
            retries += 1
            time.sleep(0.15)
        else:
            raise SystemExit(f"no answer for {name}")
        _, no, yes, _, cycles = struct.unpack(p.RESULT_FMT, msg[1])
        rows.append([str(name), int(label), no, yes, round(cycles / 216e3, 3)])
        if (n + 1) % 1000 == 0:
            print(n + 1, flush=True)
with open(args.out, "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["image", "label", "not_person_int8", "person_int8", "inference_ms"])
    w.writerows(rows)
y = np.array([r[1] for r in rows])
pred = np.array([int(r[3] > r[2]) for r in rows])
print(f"images {len(y)} retries {retries} accuracy {np.mean(pred == y):.4f} "
      f"person_found {np.mean(pred[y == 1]):.4f} false_alarm {np.mean(pred[y == 0]):.4f}")
