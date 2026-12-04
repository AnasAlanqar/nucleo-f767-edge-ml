#!/usr/bin/env python3
"""Seeded test vectors for the C vs Rust kernels (little-endian raw files)."""
import pathlib

import numpy as np

N_MAT, N_TAPS, N_SAMPLES, N_FFT, SEED = 64, 64, 256, 256, 20261204


def main():
    out = pathlib.Path(__file__).resolve().parent / "vectors"
    out.mkdir(exist_ok=True)
    rng = np.random.default_rng(SEED)
    for name in ("mat_a", "mat_b"):
        rng.integers(-128, 128, N_MAT * N_MAT, dtype=np.int8).tofile(out / f"{name}.bin")
    rng.integers(-1024, 1024, N_TAPS, dtype=np.int16).tofile(out / "fir_h.bin")
    rng.integers(-32768, 32768, N_SAMPLES, dtype=np.int16).tofile(out / "fir_x.bin")
    rng.uniform(-1, 1, 2 * N_FFT).astype(np.float32).tofile(out / "fft_x.bin")
    k = np.arange(N_FFT // 2)
    tw = np.empty(N_FFT, dtype=np.float32)
    tw[0::2], tw[1::2] = np.cos(2 * np.pi * k / N_FFT), -np.sin(2 * np.pi * k / N_FFT)
    tw.tofile(out / "fft_tw.bin")


if __name__ == "__main__":
    main()
