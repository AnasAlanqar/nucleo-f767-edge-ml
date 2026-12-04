# C vs Rust kernels: findings

Data: results/bench_c_vs_rust.csv (git b200d949, N=101, 216 MHz, caches on,
data in DTCM). Full table: bench_c_vs_rust_table.md. Every build's output was
checked before its timing was recorded (integers exact vs numpy, FFT within
1.4e-07 relative and bit-identical across builds).

Median cycles:

| kernel | C -O3 | C -O3 -funroll-loops | Rust opt-level=3 indexed | Rust opt-level=3 iterator |
|---|---|---|---|---|
| int8 matmul 64x64 | 953239 | 641808 | 543605 | 736564 |
| Q15 FIR 64 taps | 55583 | 41903 | 93582 | 38577 |
| float FFT 256 | 30228 | 25425 | 30125 | not built |

Rust was built with fat LTO and one codegen unit. The unrolled C build has no LTO.

What the disassembly shows:
- matmul: GCC -O3 keeps a 5-instruction inner loop with one SMLABB. LLVM fully
  unrolls the 64-step loop (indexed variant). Neither uses a dual-MAC SIMD
  instruction. Adding -funroll-loops closes most, not all, of the gap.
- FIR, indexed Rust: bounds checks stay inside the inner loop (conditional
  branches to panic_bounds_check). It is the slowest FIR build.
- FIR, iterator Rust: no per-tap bounds check; unrolled. SMLALDX (dual MAC)
  appears only in the unroll epilogue; the main unrolled body is scalar SMLALBB.
- FFT: Rust is level with plain C -O3 and behind unrolled C. The reason was not
  investigated.

What this does not show: that either language is faster. The large gaps follow
compiler defaults (GCC does not unroll like this at -O3, LLVM does) and, for
indexed FIR, bounds checks. Different source style, flags or compiler versions
can reorder these rows.
