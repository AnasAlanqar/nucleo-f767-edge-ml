/* Plain scalar C: no intrinsics, no unrolling pragmas. Rust twins are in
 * firmware-rust/src/bin/kernels.rs. */
#include "kernels.h"

__attribute__((noinline)) void matmul_s8(const int8_t *a, const int8_t *b, int32_t *c)
{
    for (int i = 0; i < N_MAT; i++)
        for (int j = 0; j < N_MAT; j++) {
            int32_t acc = 0;
            for (int k = 0; k < N_MAT; k++)
                acc += (int32_t)a[i * N_MAT + k] * (int32_t)b[k * N_MAT + j];
            c[i * N_MAT + j] = acc;
        }
}

/* Zero history before x[0]; 64-bit accumulator, saturate after >> 15. */
__attribute__((noinline)) void fir_q15(const int16_t *h, const int16_t *x, int16_t *y)
{
    for (int n = 0; n < N_SAMPLES; n++) {
        int64_t acc = 0;
        int taps = n + 1 < N_TAPS ? n + 1 : N_TAPS;
        for (int k = 0; k < taps; k++)
            acc += (int32_t)h[k] * (int32_t)x[n - k];
        acc >>= 15;
        if (acc > INT16_MAX) acc = INT16_MAX;
        if (acc < INT16_MIN) acc = INT16_MIN;
        y[n] = (int16_t)acc;
    }
}

/* Radix-2 decimation in time. tw holds N/2 pairs (cos, -sin). */
__attribute__((noinline)) void fft_f32(float *d, const float *tw)
{
    for (unsigned i = 1, j = 0; i < N_FFT; i++) {
        unsigned bit = N_FFT >> 1;
        for (; j & bit; bit >>= 1) j ^= bit;
        j ^= bit;
        if (i < j) {
            float re = d[2 * i], im = d[2 * i + 1];
            d[2 * i] = d[2 * j];
            d[2 * i + 1] = d[2 * j + 1];
            d[2 * j] = re;
            d[2 * j + 1] = im;
        }
    }
    for (unsigned len = 2; len <= N_FFT; len <<= 1) {
        unsigned half = len / 2, step = N_FFT / len;
        for (unsigned i = 0; i < N_FFT; i += len)
            for (unsigned k = 0; k < half; k++) {
                float wr = tw[2 * k * step], wi = tw[2 * k * step + 1];
                unsigned p = 2 * (i + k), q = 2 * (i + k + half);
                float tr = d[q] * wr - d[q + 1] * wi;
                float ti = d[q] * wi + d[q + 1] * wr;
                d[q] = d[p] - tr;
                d[q + 1] = d[p + 1] - ti;
                d[p] += tr;
                d[p + 1] += ti;
            }
    }
}
