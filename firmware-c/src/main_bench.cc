// TFLM benchmark: one model per firmware image (-DMODEL_SINE or -DMODEL_PERSON).
// Prints the raw outputs for every test input, then one CSV timing row.
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "bench.h"
#include "board.h"
#include "git_info.h"
#include "tensorflow/lite/micro/cortex_m_generic/debug_log_callback.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/schema/schema_generated.h"

#if defined(MODEL_SINE)
#include "asset_sine.h"
#define MODEL_NAME "sine"
#define MODEL_DATA sine_model
constexpr int kArenaSize = 4 * 1024;
#else
#include "asset_person.h"
#define MODEL_NAME "person"
#define MODEL_DATA person_model
constexpr int kArenaSize = 100 * 1024;
#endif

#ifndef BENCH_RUNS
#define BENCH_RUNS 50
#endif
constexpr int kWarmup = 5;

#if ARENA_AXI
#define ARENA_SECTION __attribute__((section(".axi_bss")))
#define ARENA_NAME "axi"
#else
#define ARENA_SECTION
#define ARENA_NAME "dtcm"
#endif

ARENA_SECTION alignas(16) static uint8_t arena[kArenaSize];

static void log_cb(const char *s) { printf("%s", s); }

static void check(bool ok, const char *what) { if (!ok) fatal(what); }

static int compare_u32(const void *a, const void *b)
{
    uint32_t x = *static_cast<const uint32_t *>(a), y = *static_cast<const uint32_t *>(b);
    return (x > y) - (x < y);
}

static uint32_t flash_image_bytes()
{
    extern uint8_t _sidata, _sdata, _edata;
    return (reinterpret_cast<uint32_t>(&_sidata) - FLASH_BASE) +
           static_cast<uint32_t>(&_edata - &_sdata);
}

int main()
{
    board_init();
    board_banner("bench_" MODEL_NAME);
    RegisterDebugLogCallback(log_cb);

    memset(arena, 0, sizeof(arena));    // .axi_bss is not zeroed by startup
    const tflite::Model *model = tflite::GetModel(MODEL_DATA);
    check(model->version() == TFLITE_SCHEMA_VERSION, "schema version");

#if defined(MODEL_SINE)
    static tflite::MicroMutableOpResolver<1> resolver;
    check(resolver.AddFullyConnected() == kTfLiteOk, "add op");
#else
    static tflite::MicroMutableOpResolver<5> resolver;
    check(resolver.AddAveragePool2D() == kTfLiteOk, "add op");
    check(resolver.AddConv2D() == kTfLiteOk, "add op");
    check(resolver.AddDepthwiseConv2D() == kTfLiteOk, "add op");
    check(resolver.AddReshape() == kTfLiteOk, "add op");
    check(resolver.AddSoftmax() == kTfLiteOk, "add op");
#endif

    static tflite::MicroInterpreter interpreter(model, resolver, arena, kArenaSize);
    check(interpreter.AllocateTensors() == kTfLiteOk, "AllocateTensors (arena too small?)");
    TfLiteTensor *in = interpreter.input(0);
    TfLiteTensor *out = interpreter.output(0);

#if defined(MODEL_SINE)
    const int n_inputs = sine_inputs_len;
    auto load = [&](int i) { in->data.int8[0] = sine_inputs[i]; };
#else
    const int n_inputs = 2;
    check(in->bytes == image_person_len, "input size");
    auto load = [&](int i) {
        memcpy(in->data.int8, i == 0 ? image_person : image_no_person, image_person_len);
    };
#endif

    for (int i = 0; i < n_inputs; i++) {
        load(i);
        check(interpreter.Invoke() == kTfLiteOk, "Invoke");
        printf("OUT,%s,%d", MODEL_NAME, i);
        for (size_t k = 0; k < out->bytes; k++) printf(",%d", out->data.int8[k]);
        printf("\r\n");
    }

    static uint32_t cycles[BENCH_RUNS];
    for (int i = -kWarmup; i < BENCH_RUNS; i++) {
        load(0);    // outside the timed region
        bench_t b;
        bench_start(&b);
        TfLiteStatus status = interpreter.Invoke();
        uint64_t c = bench_stop(&b);
        check(status == kTfLiteOk, "Invoke");
        check(c <= UINT32_MAX, "cycle count overflow");
        if (i >= 0) cycles[i] = static_cast<uint32_t>(c);
    }
    qsort(cycles, BENCH_RUNS, sizeof(cycles[0]), compare_u32);
    uint32_t median = (cycles[(BENCH_RUNS - 1) / 2] + cycles[BENCH_RUNS / 2]) / 2;

    printf("CSV,%s,%s,%s,%s,%s,%s,%u,%lu,%lu,%lu,%lu,%.4f,%d,%s\r\n",
           MODEL_NAME, KERNELS_NAME,
           (SCB->CCR & SCB_CCR_IC_Msk) ? "on" : "off",
           (SCB->CCR & SCB_CCR_DC_Msk) ? "on" : "off",
           OPT_NAME, ARENA_NAME,
           static_cast<unsigned>(interpreter.arena_used_bytes()),
           static_cast<unsigned long>(flash_image_bytes()),
           static_cast<unsigned long>(cycles[0]), static_cast<unsigned long>(median),
           static_cast<unsigned long>(cycles[BENCH_RUNS - 1]),
           static_cast<double>(median) * 1000.0 / SystemCoreClock,
           BENCH_RUNS, GIT_HASH);
    printf("DONE\r\n");

    for (;;) {
        HAL_GPIO_TogglePin(LED_PORT, LED_GREEN);
        HAL_Delay(500);
    }
}
