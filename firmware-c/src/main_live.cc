// Phase 3: person detection on frames received over the VCP (docs/PROTOCOL.md).
#include <stdio.h>
#include <string.h>

#include "bench.h"
#include "board.h"
#include "proto.h"
#include "asset_person.h"
#include "tensorflow/lite/micro/micro_interpreter.h"
#include "tensorflow/lite/micro/micro_mutable_op_resolver.h"
#include "tensorflow/lite/micro/schema/schema_generated.h"

constexpr int kArenaSize = 84 * 1024;
constexpr uint32_t kRingSize = 4096;
alignas(16) static uint8_t arena[kArenaSize];
static volatile uint8_t ring[kRingSize];   // filled by USART3_IRQHandler
static volatile uint32_t ring_head;
static volatile uint32_t rx_errors;        // overrun, framing, noise, ring full
static volatile uint32_t ring_tail;
static uint8_t payload[PROTO_MAX_PAYLOAD];

struct __attribute__((packed)) Result {
    uint32_t frame_no;
    int8_t not_person, person;
    uint32_t rx_cycles, inference_cycles;
};
struct __attribute__((packed)) Stats {
    uint32_t frames_ok, crc_errors, length_errors, type_errors, timeouts,
             uart_errors, uptime_ms, sysclk_hz;
};
static Stats stats;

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
    board_banner("live");

    const tflite::Model *model = tflite::GetModel(person_model);
    check(model->version() == TFLITE_SCHEMA_VERSION, "schema version");
    static tflite::MicroMutableOpResolver<5> resolver;
    check(resolver.AddAveragePool2D() == kTfLiteOk && resolver.AddConv2D() == kTfLiteOk &&
          resolver.AddDepthwiseConv2D() == kTfLiteOk && resolver.AddReshape() == kTfLiteOk &&
          resolver.AddSoftmax() == kTfLiteOk, "add ops");
    static tflite::MicroInterpreter interpreter(model, resolver, arena, kArenaSize);
    check(interpreter.AllocateTensors() == kTfLiteOk, "AllocateTensors");
    TfLiteTensor *in = interpreter.input(0);
    TfLiteTensor *out = interpreter.output(0);
    check(in->bytes == PROTO_MAX_PAYLOAD, "input size");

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
                Result r;
                r.rx_cycles = static_cast<uint32_t>(bench_now() - frame_start);
                HAL_GPIO_WritePin(LED_PORT, LED_GREEN | LED_RED, GPIO_PIN_RESET);
                HAL_GPIO_WritePin(LED_PORT, LED_BLUE, GPIO_PIN_SET);
                for (uint32_t i = 0; i < PROTO_MAX_PAYLOAD; i++)
                    in->data.int8[i] = static_cast<int8_t>(payload[i] - 128);
                bench_t b;
                bench_start(&b);
                check(interpreter.Invoke() == kTfLiteOk, "Invoke");
                r.inference_cycles = static_cast<uint32_t>(bench_stop(&b));
                r.frame_no = ++stats.frames_ok;
                r.not_person = out->data.int8[0];
                r.person = out->data.int8[1];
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
