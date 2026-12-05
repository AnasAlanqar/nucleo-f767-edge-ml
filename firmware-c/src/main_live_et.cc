// Same protocol as main_live.cc, running our own model with ExecuTorch (Cortex-M
// backend). Scores are softmax probabilities mapped to int8.
#include <stdio.h>
#include <string.h>
#include <sys/time.h>

#include "bench.h"
#include "board.h"
#include "proto.h"
#include "personnet_pte.h"
#include <math.h>
#include <executorch/extension/data_loader/buffer_data_loader.h>
#include <executorch/runtime/executor/program.h>
#include <executorch/runtime/platform/platform.h>
#include <executorch/runtime/platform/runtime.h>

using namespace executorch::runtime;
using executorch::aten::ScalarType;
using executorch::aten::Tensor;
using executorch::aten::TensorImpl;
using executorch::extension::BufferDataLoader;

constexpr uint32_t kRingSize = 4096;
// The model needs 99 KB of working memory, too much for DTCM next to the rest, so
// it lives in AXI SRAM (cached). The TFLM firmware keeps its arena in DTCM.
constexpr size_t kMethodSize = 48 * 1024, kPlannedSize = 100 * 1024, kTempSize = 4 * 1024;
alignas(16) static uint8_t method_pool[kMethodSize], temp_pool[kTempSize];
alignas(16) static uint8_t planned_pool[kPlannedSize] __attribute__((section(".axi_bss")));
alignas(16) static float input_data[PROTO_MAX_PAYLOAD] __attribute__((section(".axi_bss")));
static volatile uint8_t ring[kRingSize];   // filled by USART3_IRQHandler
static volatile uint32_t ring_head;
static volatile uint32_t rx_errors;        // overrun, framing, noise, ring full
static volatile uint32_t ring_tail;
static uint8_t payload[PROTO_MAX_PAYLOAD];

struct __attribute__((packed)) Reply {
    uint32_t frame_no;
    int8_t not_person, person;
    uint32_t rx_cycles, inference_cycles;
};
struct __attribute__((packed)) Stats {
    uint32_t frames_ok, crc_errors, length_errors, type_errors, timeouts,
             uart_errors, uptime_ms, sysclk_hz;
};
static Stats stats;

// ExecuTorch's platform layer asks for the time; millisecond ticks are enough.
extern "C" int _gettimeofday(struct timeval *tv, void *)
{
    uint32_t ms = HAL_GetTick();
    tv->tv_sec = ms / 1000;
    tv->tv_usec = (ms % 1000) * 1000;
    return 0;
}

// Replaces ExecuTorch's weak log hook, whose default writes to stderr and faulted here.
extern "C" void et_pal_emit_log_message(et_timestamp_t, et_pal_log_level_t level, const char *file,
                                        const char *, size_t line, const char *message, size_t)
{
    printf("ET %c %s:%u %s\r\n", static_cast<char>(level), file, static_cast<unsigned>(line), message);
}

static void check(bool ok, const char *what) { if (!ok) fatal(what); }

// Reception is by interrupt, one byte at a time. An earlier DMA version parsed
// bytes that did not match what was on the wire (see PROGRESS.md).
extern "C" void USART3_IRQHandler()
{
    uint32_t isr = USART3->ISR;
    if (isr & (USART_ISR_ORE | USART_ISR_FE | USART_ISR_NE)) {
        USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NCF;
        rx_errors++;
    }
    if (isr & USART_ISR_RXNE) {
        uint8_t byte = static_cast<uint8_t>(USART3->RDR);
        uint32_t next = (ring_head + 1) % kRingSize;
        if (next == ring_tail) {
            rx_errors++;
        } else {
            ring[ring_head] = byte;
            ring_head = next;
        }
    }
}

static void rx_start()
{
    USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NCF;
    HAL_NVIC_SetPriority(USART3_IRQn, 1, 0);
    HAL_NVIC_EnableIRQ(USART3_IRQn);
    USART3->CR1 |= USART_CR1_RXNEIE;
}

static void send(uint8_t type, const void *data, uint16_t len)
{
    static uint8_t tx[64 + PROTO_OVERHEAD];
    size_t n = proto_encode(tx, type, static_cast<const uint8_t *>(data), len);
    HAL_UART_Transmit(&huart3, tx, static_cast<uint16_t>(n), 100);
}

static void send_error(uint8_t code) { send(MSG_ERROR, &code, 1); }

int main()
{
    board_init();
    board_banner("live_et");

    runtime_init();
    static BufferDataLoader loader(personnet_pte, sizeof(personnet_pte));
    static Result<Program> program = Program::load(&loader);
    check(program.ok(), "program load");
    auto meta = program->method_meta("forward");
    check(meta.ok() && meta->num_memory_planned_buffers() == 1, "method meta");
    size_t planned_size = static_cast<size_t>(meta->memory_planned_buffer_size(0).get());
    printf("planned_bytes=%u\r\n", static_cast<unsigned>(planned_size));
    check(planned_size <= kPlannedSize, "planned pool too small");
    static Span<uint8_t> spans[1] = {{planned_pool, planned_size}};
    static HierarchicalAllocator planned({spans, 1});
    static MemoryAllocator method_alloc(kMethodSize, method_pool);
    static MemoryAllocator temp_alloc(kTempSize, temp_pool);
    static MemoryManager manager(&method_alloc, &planned, &temp_alloc);
    static Result<Method> method = program->load_method("forward", &manager);
    check(method.ok(), "load_method");
    printf("method_bytes=%u\r\n", static_cast<unsigned>(method_alloc.used_size()));

    auto info = meta->input_tensor_meta(0);
    check(info.ok() && info->nbytes() == sizeof(input_data), "input size");
    static TensorImpl::SizesType sizes[4];
    static TensorImpl::DimOrderType order[4];
    static TensorImpl::StridesType strides[4];
    for (int i = 0; i < 4; i++) {
        sizes[i] = info->sizes()[i];
        order[i] = info->dim_order()[i];
    }
    for (int i = 3, stride = 1; i >= 0; i--) {
        strides[order[i]] = stride;
        stride *= sizes[order[i]];
    }
    static TensorImpl impl(ScalarType::Float, 4, sizes, input_data, order, strides);
    static Tensor input(&impl);

    proto_parser_t parser;
    proto_init(&parser, payload, sizeof(payload));
    rx_start();
    printf("READY baud=%lu\r\n", static_cast<unsigned long>(huart3.Init.BaudRate));

    uint64_t frame_start = 0;
    for (;;) {
        while (ring_tail != ring_head) {
            uint8_t byte = ring[ring_tail];
            ring_tail = (ring_tail + 1) % kRingSize;
            proto_event_t ev = proto_feed(&parser, byte, HAL_GetTick());
            // State 1: a first sync byte was just accepted, including the one
            // that ends a timed-out frame.
            if (byte == PROTO_SYNC0 && parser.state == 1) frame_start = bench_now();
            if (ev == PROTO_BAD_CRC) { stats.crc_errors++; send_error(PROTO_ERR_CRC); }
            if (ev == PROTO_BAD_LENGTH) { stats.length_errors++; send_error(PROTO_ERR_LENGTH); }
            if (ev != PROTO_MESSAGE) continue;

            if (parser.type == MSG_PING && parser.len <= 64) {
                send(MSG_PONG, payload, parser.len);
            } else if (parser.type == MSG_STATS_REQ) {
                stats.timeouts = parser.timeouts;
                stats.uart_errors = rx_errors;
                stats.uptime_ms = HAL_GetTick();
                stats.sysclk_hz = SystemCoreClock;
                send(MSG_STATS, &stats, sizeof(stats));
            } else if (parser.type == MSG_FRAME && parser.len == PROTO_MAX_PAYLOAD) {
                Reply r;
                r.rx_cycles = static_cast<uint32_t>(bench_now() - frame_start);
                HAL_GPIO_WritePin(LED_PORT, LED_GREEN | LED_RED, GPIO_PIN_RESET);
                HAL_GPIO_WritePin(LED_PORT, LED_BLUE, GPIO_PIN_SET);
                for (uint32_t i = 0; i < PROTO_MAX_PAYLOAD; i++)
                    input_data[i] = (static_cast<int>(payload[i]) - 128) / 128.0f;
                bench_t b;
                bench_start(&b);   // includes the input copy and float<->int8 steps
                check(method->set_input(input, 0) == Error::Ok, "set_input");
                check(method->execute() == Error::Ok, "execute");
                r.inference_cycles = static_cast<uint32_t>(bench_stop(&b));
                const float *logits = method->get_output(0).toTensor().const_data_ptr<float>();
                float yes = 1.0f / (1.0f + expf(logits[0] - logits[1]));
                r.frame_no = ++stats.frames_ok;
                r.not_person = static_cast<int8_t>(lroundf((1.0f - yes) * 255.0f) - 128);
                r.person = static_cast<int8_t>(lroundf(yes * 255.0f) - 128);
                HAL_GPIO_WritePin(LED_PORT, LED_BLUE, GPIO_PIN_RESET);
                HAL_GPIO_WritePin(LED_PORT, r.person > r.not_person ? LED_GREEN : LED_RED,
                                  GPIO_PIN_SET);
                send(MSG_RESULT, &r, sizeof(r));
            } else {
                stats.type_errors++;
                send_error(PROTO_ERR_TYPE);
            }
        }
    }
}
