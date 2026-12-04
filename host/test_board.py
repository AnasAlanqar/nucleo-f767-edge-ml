#!/usr/bin/env python3
"""Protocol conformance test against whatever firmware is on the board.

Writes results/protocol_<name>.csv. --name live or rust selects the baud rate
and the firmware-specific checks.
"""
import argparse
import csv
import pathlib
import random
import subprocess
import sys
import time

import serial

import protocol as p
from monitor import CHIP, find_port

ROOT = pathlib.Path(__file__).resolve().parent.parent


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--name", choices=["live", "rust"], required=True)
    ap.add_argument("--baud", type=int, help="default: 2000000 live, 921600 rust")
    ap.add_argument("--port", default=find_port())
    ap.add_argument("--pings", type=int, default=500)
    args = ap.parse_args()
    baud = args.baud or (2000000 if args.name == "live" else 921600)
    results = []

    def check(name, ok, detail=""):
        results.append((name, "pass" if ok else "FAIL", detail))
        print(f"[{'PASS' if ok else 'FAIL'}] {name} {detail}")

    with serial.Serial(args.port, baud, timeout=0.01) as ser:
        subprocess.run(["probe-rs", "reset", "--connect-under-reset", "--chip", CHIP], check=True)
        time.sleep(5.5 if args.name == "rust" else 2.5)
        link = p.Link(ser)
        rng = random.Random(1234)

        good = 0
        for _ in range(args.pings):
            data = rng.randbytes(rng.randint(0, 64))
            good += link.request(p.PING, data, p.PONG) == data
        check("ping_echo", good == args.pings, f"{good}/{args.pings}")

        before = link.stats()
        check("stats", bool(before) and before["sysclk_hz"] == 216_000_000, str(before))

        bad = bytearray(p.encode(p.PING, b"corrupt me"))
        bad[7] ^= 0x01
        ser.reset_input_buffer()
        ser.write(bytes(bad))
        reply = link.receive()
        check("bad_crc_reported", reply == (p.ERROR, b"\x01"), str(reply))
        check("recovers_after_bad_crc", link.request(p.PING, b"a", p.PONG) == b"a")

        ser.write(p.encode(p.PING, bytes(40))[:20])     # truncated
        time.sleep(0.3)
        check("recovers_after_truncation", link.request(p.PING, b"b", p.PONG) == b"b")

        ser.reset_input_buffer()
        link.queue.clear()
        ser.write(b"\xa5\x5a\x01\xff\xff")              # impossible length
        reply = link.receive()
        check("bad_length_reported", reply == (p.ERROR, b"\x02"), str(reply))

        ser.write(rng.randbytes(2000))                  # line noise
        time.sleep(0.4)
        check("recovers_after_noise", link.request(p.PING, b"c", p.PONG) == b"c")

        after = link.stats()
        check("error_counters", bool(after) and after["crc_errors"] >= 1
              and after["timeouts"] >= 1 and after["length_errors"] >= 1, str(after))

        if args.name == "rust":
            s1 = link.status()
            time.sleep(1.0)
            s2 = link.status((-57, 57))
            ok = bool(s1 and s2)
            check("status_uptime_advances", ok and 900 < s2["uptime_ms"] - s1["uptime_ms"] < 1500)
            check("status_temperature", ok and 0 < s2["die_temp_millic"] < 90000,
                  str(s2 and s2["die_temp_millic"]))
            check("status_rng_changes", ok and s1["rng"] != s2["rng"])
            check("status_stores_result",
                  ok and (s2["last_not_person"], s2["last_person"]) == (-57, 57))

    path = ROOT / "results" / f"protocol_{args.name}.csv"
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["check", "result", "detail"])
        w.writerows(results)
    return 0 if all(r[1] == "pass" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
