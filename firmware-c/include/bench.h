/* Cycle-accurate timing with DWT->CYCCNT.
 * CYCCNT is 32-bit and wraps every ~19.9 s at 216 MHz. bench_now() extends it
 * to 64 bits; SysTick calls it every 1 ms so no wrap can be missed (provided
 * interrupts are never masked for more than one wrap period). */
#ifndef BENCH_H
#define BENCH_H
#include <stdbool.h>
#include <stdint.h>
#include "stm32f7xx.h"

#ifdef __cplusplus
extern "C" {
#endif

bool     bench_init(void);   /* false if the counter does not advance */
uint64_t bench_now(void);

#ifdef __cplusplus
}
#endif

typedef struct { uint64_t start; } bench_t;

static inline void bench_start(bench_t *b)
{
    __DSB(); __ISB();
    b->start = bench_now();
}

/* Elapsed core cycles, including the (small, constant) timer overhead. */
static inline uint64_t bench_stop(const bench_t *b)
{
    __DSB();
    return bench_now() - b->start;
}
#endif
