#!/usr/bin/env python3
"""Log button presses reported by the Rust firmware's STATUS message."""
import datetime
import pathlib
import sys
import time

import serial

import protocol as p
from monitor import find_port

LOG = pathlib.Path(__file__).resolve().parent.parent / "results" / "phase5_button.txt"


def main():
    with serial.Serial(find_port(), 921600, timeout=0.01) as ser, LOG.open("w") as log:
        link = p.Link(ser)
        first = last = None
        end = time.monotonic() + 1800
        while time.monotonic() < end:
            st = link.status()
            if st:
                n = st["button_presses"]
                first = n if first is None else first
                if n != last:
                    line = f"{datetime.datetime.now():%H:%M:%S} button_presses={n}"
                    print(line, flush=True)
                    log.write(line + "\n")
                    log.flush()
                    last = n
                if n - first >= 3:
                    return 0
            time.sleep(0.5)
    return 1


if __name__ == "__main__":
    sys.exit(main())
