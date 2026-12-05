#!/usr/bin/env python3
"""Send every frame of a video to whatever live firmware is flashed; save scores."""
import argparse
import csv
import pathlib
import struct
import subprocess
import sys
import time

import cv2
import serial

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "host"))
import protocol as p                    # noqa: E402
from live_demo import to_model_input    # noqa: E402
from monitor import CHIP, find_port     # noqa: E402

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("video")
ap.add_argument("--out", required=True)
args = ap.parse_args()
cap, rows = cv2.VideoCapture(args.video), []
with serial.Serial(find_port(), 2000000, timeout=0.01) as ser:
    subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
    time.sleep(1.5)
    link = p.Link(ser)
    assert link.request(p.PING, b"hello", p.PONG) == b"hello", "live firmware not responding"
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        ser.write(p.encode(p.FRAME, to_model_input(frame)[1].tobytes()))
        msg = link.receive(timeout=1)
        assert msg and msg[0] == p.RESULT, f"no result for frame {len(rows)}"
        _, no, yes, _, cycles = struct.unpack(p.RESULT_FMT, msg[1])
        rows.append([len(rows), no, yes, round(cycles / 216e3, 2)])
with open(args.out, "w", newline="") as f:
    csv.writer(f).writerows([["frame", "not_person_int8", "person_int8", "inference_ms"], *rows])
print("frames", len(rows), "person", sum(r[2] > r[1] for r in rows))
