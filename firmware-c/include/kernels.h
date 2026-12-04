#ifndef KERNELS_H
#define KERNELS_H
#include <stdint.h>
#define N_MAT 64
#define N_TAPS 64
#define N_SAMPLES 256
#define N_FFT 256
void matmul_s8(const int8_t *a, const int8_t *b, int32_t *c);
void fir_q15(const int16_t *h, const int16_t *x, int16_t *y);
void fft_f32(float *data, const float *tw); /* in place, interleaved complex */
#endif
