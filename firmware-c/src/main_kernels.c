/* Phase 6, C side: print kernel outputs, then timings. Data is in DTCM. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "bench.h"
#include "board.h"
#include "git_info.h"
#include "kernels.h"
#include "vectors.h"

#define RUNS 101
#define WARMUP 5

static int8_t a[N_MAT * N_MAT], b[N_MAT * N_MAT];
static int32_t c[N_MAT * N_MAT];
static int16_t h[N_TAPS], x[N_SAMPLES], y[N_SAMPLES];
static float fft_in[2 * N_FFT], fft[2 * N_FFT], tw[N_FFT];

static void run_matmul(void) { matmul_s8(a, b, c); }
static void run_fir(void) { fir_q15(h, x, y); }
static void prep_fft(void) { memcpy(fft, fft_in, sizeof(fft)); }
static void run_fft(void) { fft_f32(fft, tw); }
static void none(void) { }

static int cmp(const void *p, const void *q)
{
    uint32_t u = *(const uint32_t *)p, v = *(const uint32_t *)q;
    return (u > v) - (u < v);
}

static void time_kernel(const char *name, void (*prep)(void), void (*run)(void))
{
    static uint32_t cycles[RUNS];
    for (int i = -WARMUP; i < RUNS; i++) {
        prep();
        bench_t t;
        bench_start(&t);
        run();
        __asm__ volatile("" ::: "memory");
        uint32_t d = (uint32_t)bench_stop(&t);
        if (i >= 0) cycles[i] = d;
    }
    qsort(cycles, RUNS, sizeof(cycles[0]), cmp);
    printf("CSV,%s,%lu,%lu,%lu,%d,%s\r\n", name, (unsigned long)cycles[0],
           (unsigned long)cycles[RUNS / 2], (unsigned long)cycles[RUNS - 1], RUNS, GIT_HASH);
}

static void dump(const char *name, const uint32_t *v, int n)
{
    for (int i = 0; i < n; i += 8) {
        printf("OUT,%s,%d", name, i);
        for (int k = i; k < i + 8 && k < n; k++) printf(",%08lx", (unsigned long)v[k]);
        printf("\r\n");
    }
}

int main(void)
{
    board_init();
    board_banner("kernels_c");
    memcpy(a, vec_mat_a, sizeof(a));
    memcpy(b, vec_mat_b, sizeof(b));
    memcpy(h, vec_fir_h, sizeof(h));
    memcpy(x, vec_fir_x, sizeof(x));
    memcpy(fft_in, vec_fft_x, sizeof(fft_in));
    memcpy(tw, vec_fft_tw, sizeof(tw));

    run_matmul();
    run_fir();
    prep_fft();
    run_fft();
    dump("matmul", (const uint32_t *)c, N_MAT * N_MAT);
    static uint32_t words[N_SAMPLES];
    for (int i = 0; i < N_SAMPLES; i++) words[i] = (uint32_t)(int32_t)y[i];
    dump("fir", words, N_SAMPLES);
    static uint32_t bits[2 * N_FFT];
    memcpy(bits, fft, sizeof(bits));
    dump("fft", bits, 2 * N_FFT);

    time_kernel("matmul", none, run_matmul);
    time_kernel("fir", none, run_fir);
    time_kernel("fft", prep_fft, run_fft);
    printf("DONE\r\n");
    for (;;) { }
}
