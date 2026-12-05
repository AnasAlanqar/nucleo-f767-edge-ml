#!/usr/bin/env python3
"""Build desktop TFLM and compare its scores with the board's on every test image."""
import csv
import pathlib
import subprocess
import tempfile

import numpy as np

ROOT = pathlib.Path(__file__).resolve().parents[2]
GEN = ROOT / "firmware-c/third_party/tflm-gen/reference"
build = pathlib.Path(tempfile.mkdtemp())
flags = ["-O2", "-DTF_LITE_STATIC_MEMORY", "-DTF_LITE_DISABLE_X86_NEON", f"-I{GEN}",
         f"-I{GEN}/third_party/flatbuffers/include", f"-I{GEN}/third_party/gemmlowp",
         f"-I{GEN}/third_party/ruy"]
objects = []
sources = [s for s in GEN.glob("tensorflow/**/*.c*") if "cortex_m" not in str(s)]
for n, src in enumerate(sources + [ROOT / "host/desktop_tflm/run.cc"]):
    obj = build / f"{n}.o"
    cc = ["gcc"] if src.suffix == ".c" else ["g++", "-std=c++17"]
    subprocess.run(cc + flags + ["-ffunction-sections", "-c", str(src), "-o", str(obj)], check=True)
    objects.append(str(obj))
subprocess.run(["g++", *objects, "-Wl,--gc-sections", "-o", str(build / "run")], check=True)

data = np.load(pathlib.Path.home() / "nucleo-ml-data/test.npz")
out = subprocess.run([str(build / "run"), str(ROOT / "models/person_detect.tflite")],
                     input=data["x"].tobytes(), capture_output=True, check=True).stdout
desktop = np.array(out.split(), int).reshape(-1, 2)
with open(ROOT / "results/accuracy_baseline.csv") as f:
    board = list(csv.DictReader(f))
assert [r["image"] for r in board] == [str(n) for n in data["name"]]
board = np.array([[int(r["not_person_int8"]), int(r["person_int8"])] for r in board])
diff = np.abs(board - desktop).max(axis=1)
with open(ROOT / "results/desktop_vs_board_person.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["image", "desktop_not_person", "desktop_person", "max_abs_diff"])
    w.writerows(zip(data["name"], desktop[:, 0], desktop[:, 1], diff))
print(f"images {len(diff)} identical {(diff == 0).sum()} max_diff {diff.max()}")
