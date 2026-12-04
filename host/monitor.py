#!/usr/bin/env python3
"""Print and log the board's serial output.

The ST-LINK buffers output while the port is closed, so with --reset the port is
opened first, the board is reset, and everything before the boot marker is dropped.
"""
import argparse
import datetime
import glob
import pathlib
import subprocess
import sys
import time

import serial

CHIP = "STM32F767ZITx"


def find_port():
    ports = sorted(glob.glob("/dev/serial/by-id/*STLink*"))
    return ports[0] if ports else "/dev/ttyACM0"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port", default=find_port())
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--log", help="log file (default: results/logs/<timestamp>.log)")
    ap.add_argument("--reset", action="store_true", help="reset the board first")
    ap.add_argument("--seconds", type=float, help="stop after this long")
    ap.add_argument("--until", help="stop after a line containing this text")
    args = ap.parse_args()

    root = pathlib.Path(__file__).resolve().parent.parent
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    log = pathlib.Path(args.log) if args.log else root / "results" / "logs" / f"{stamp}.log"
    log.parent.mkdir(parents=True, exist_ok=True)

    with serial.Serial(args.port, args.baud, timeout=0.2) as ser, log.open("w") as out:
        skipping = False
        if args.reset:
            # Drain what the ST-LINK buffered while the port was closed.
            drain_end = time.monotonic() + 1.0
            while time.monotonic() < drain_end:
                ser.read(4096)
            subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
            skipping = True
        start = time.monotonic()
        pending = b""
        try:
            while args.seconds is None or time.monotonic() - start < args.seconds:
                pending += ser.read(ser.in_waiting or 1)
                while b"\n" in pending:
                    raw, pending = pending.split(b"\n", 1)
                    line = raw.decode("utf-8", "replace").rstrip("\r")
                    if skipping:
                        if "=== BOOT" not in line:
                            continue
                        skipping = False
                    print(line, flush=True)
                    out.write(line + "\n")
                    out.flush()
                    if args.until and args.until in line:
                        return 0
        except KeyboardInterrupt:
            pass
    return 1 if args.until or skipping else 0


if __name__ == "__main__":
    sys.exit(main())
