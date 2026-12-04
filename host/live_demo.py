#!/usr/bin/env python3
"""Webcam (or video file) -> board person detection -> live view and latency log.

Frames are sent one at a time (stop and wait). Latency per frame:
  rx_ms        board: first sync byte to last CRC byte (the transfer)
  inference_ms board: Invoke() only
  other_ms     round trip minus the two above (USB buffering, reply, host)
  rtt_ms       host: before write to result decoded
Nothing from the camera is saved unless --record is given.
"""
import argparse
import csv
import pathlib
import struct
import subprocess
import time

import cv2
import numpy as np
import serial

import protocol as p
from monitor import CHIP, find_port

ROOT = pathlib.Path(__file__).resolve().parent.parent


def to_model_input(frame):
    """Centre crop to square, 96x96 grayscale."""
    h, w = frame.shape[:2]
    s = min(h, w)
    crop = frame[(h - s) // 2:(h + s) // 2, (w - s) // 2:(w + s) // 2]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return crop, cv2.resize(gray, (96, 96), interpolation=cv2.INTER_AREA)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default=find_port())
    ap.add_argument("--baud", type=int, default=2000000, help="must match LIVE_BAUD")
    ap.add_argument("--camera", type=int, default=0)
    ap.add_argument("--video", help="play this file in real time instead of the camera")
    ap.add_argument("--seconds", type=float, help="stop after this long")
    ap.add_argument("--headless", action="store_true", help="no window")
    ap.add_argument("--inject", type=int, default=0, metavar="N",
                    help="damage every Nth frame (alternating corrupt / truncated)")
    ap.add_argument("--log", default=str(ROOT / "results" / "live_latency.csv"))
    ap.add_argument("--record", help="write the annotated view to this video file")
    args = ap.parse_args()

    cam = cv2.VideoCapture(args.video or args.camera)
    if not cam.isOpened():
        raise SystemExit("cannot open camera or video")
    video = None
    counts = dict(sent=0, ok=0, injected=0, failed_injected=0, failed_unexpected=0)
    rows = []
    with serial.Serial(args.port, args.baud, timeout=0.01) as ser:
        subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
        time.sleep(1.5)
        link = p.Link(ser)
        if link.request(p.PING, b"hello", p.PONG) != b"hello":
            raise SystemExit("no PONG: is the live firmware flashed at this baud rate?")
        start = time.monotonic()
        try:
            while args.seconds is None or time.monotonic() - start < args.seconds:
                t0 = time.monotonic()
                if args.video:
                    # Skip to the frame a camera would be showing now.
                    due = int((t0 - start) * cam.get(cv2.CAP_PROP_FPS))
                    while cam.get(cv2.CAP_PROP_POS_FRAMES) < due and cam.grab():
                        pass
                ok, frame = cam.read()
                if not ok and args.video:
                    break
                if not ok:
                    raise SystemExit("camera read failed")
                crop, small = to_model_input(frame)
                capture_ms = (time.monotonic() - t0) * 1000
                counts["sent"] += 1
                wire = p.encode(p.FRAME, small.tobytes())
                injected = args.inject and counts["sent"] % args.inject == 0
                if injected:
                    counts["injected"] += 1
                    if counts["injected"] % 2:
                        wire = wire[:100] + bytes([wire[100] ^ 0xFF]) + wire[101:]
                    else:
                        wire = wire[:len(wire) // 2]
                link.queue.clear()
                link.decoder.buf.clear()
                ser.reset_input_buffer()
                t1 = time.monotonic()
                ser.write(wire)
                msg = link.receive(timeout=0.5)
                rtt = (time.monotonic() - t1) * 1000
                if not msg or msg[0] != p.RESULT:
                    counts["failed_injected" if injected else "failed_unexpected"] += 1
                    time.sleep(0.15)    # longer than the board's inter-byte timeout
                    continue
                counts["ok"] += 1
                frame_no, no, yes, rx_cyc, inf_cyc = struct.unpack(p.RESULT_FMT, msg[1])
                rx_ms, inf_ms = rx_cyc / 216e3, inf_cyc / 216e3
                rows.append([frame_no, round(capture_ms, 3), round(rx_ms, 3), round(inf_ms, 3),
                             round(rtt - rx_ms - inf_ms, 3), round(rtt, 3), no, yes, args.baud])
                if args.headless and not args.record:
                    continue
                view = cv2.resize(crop, (640, 640))
                fps = counts["ok"] / (time.monotonic() - start)
                lines = [f"{'PERSON' if yes > no else 'no person'}  score {(yes + 128) / 256:.2f}",
                         f"{fps:.1f} FPS",
                         f"transfer {rx_ms:.0f}  inference {inf_ms:.0f}  round trip {rtt:.0f} ms"]
                for i, text in enumerate(lines):
                    cv2.putText(view, text, (12, 32 + 30 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                                (0, 0, 0), 4)
                    cv2.putText(view, text, (12, 32 + 30 * i), cv2.FONT_HERSHEY_SIMPLEX, 0.8,
                                (0, 255, 0) if yes > no else (0, 0, 255), 2)
                view[-192:, -192:] = cv2.cvtColor(
                    cv2.resize(small, (192, 192), interpolation=cv2.INTER_NEAREST),
                    cv2.COLOR_GRAY2BGR)
                if args.record:
                    if video is None:
                        video = cv2.VideoWriter(args.record, cv2.VideoWriter_fourcc(*"mp4v"),
                                                8, (640, 640))
                    video.write(view)
                if not args.headless:
                    cv2.imshow("person detection on STM32F767 (q quits)", view)
                    if cv2.waitKey(1) & 0xFF == ord("q"):
                        break
        except KeyboardInterrupt:
            pass
        elapsed = time.monotonic() - start
        time.sleep(0.2)
        board = link.stats()
    cam.release()
    if video:
        video.release()

    with open(args.log, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["frame_no", "capture_ms", "rx_ms", "inference_ms", "other_ms", "rtt_ms",
                    "not_person_int8", "person_int8", "baud"])
        w.writerows(rows)
    summary = dict(seconds=round(elapsed, 1), **counts,
                   fps=round(counts["ok"] / elapsed, 2),
                   host_crc_errors=link.decoder.crc_errors,
                   **{f"board_{k}": v for k, v in (board or {}).items()})
    print(summary)
    if rows:
        data = np.array(rows)
        for i, name in enumerate(["capture", "rx", "inference", "other", "rtt"], 1):
            print(f"{name:10s} median {np.median(data[:, i]):8.2f} ms   "
                  f"p95 {np.percentile(data[:, i], 95):8.2f} ms")
    summary_path = pathlib.Path(args.log).with_suffix(".summary.csv")
    with summary_path.open("w", newline="") as f:
        w = csv.DictWriter(f, summary.keys())
        w.writeheader()
        w.writerow(summary)


if __name__ == "__main__":
    main()
