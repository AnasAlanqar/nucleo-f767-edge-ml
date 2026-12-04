#!/usr/bin/env python3
"""Turn a live_demo.py --record video into a README GIF."""
import argparse

import cv2
from PIL import Image

ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("video")
ap.add_argument("--out", default="docs/figures/live_demo.gif")
ap.add_argument("--start", type=float, default=0, help="skip this many seconds of playback")
ap.add_argument("--seconds", type=float, default=12)
ap.add_argument("--fps", type=float, default=5, help="playback rate, close to the demo's")
args = ap.parse_args()

cap, frames = cv2.VideoCapture(args.video), []
for _ in range(int(args.start * args.fps)):
    cap.grab()
while len(frames) < args.seconds * args.fps:
    ok, frame = cap.read()
    if not ok:
        break
    frames.append(Image.fromarray(cv2.cvtColor(cv2.resize(frame, (400, 400)), cv2.COLOR_BGR2RGB)))
if not frames:
    raise SystemExit("no frames in " + args.video)
frames[0].save(args.out, save_all=True, append_images=frames[1:],
               duration=int(1000 / args.fps), loop=0)
print(args.out, len(frames), "frames")
