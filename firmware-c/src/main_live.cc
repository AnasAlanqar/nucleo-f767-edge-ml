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

// Everything stays in DTCM: never cached, so DMA needs no cache maintenance.
constexpr int kArenaSize = 84 * 1024;
constexpr uint32_t kRingSize = 4096;
alignas(16) static uint8_t arena[kArenaSize];
static uint8_t ring[kRingSize];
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

static void rx_start()
{
    __HAL_RCC_DMA1_CLK_ENABLE();
    DMA1_Stream1->CR = 0;
    while (DMA1_Stream1->CR & DMA_SxCR_EN) { }
    DMA1_Stream1->PAR = reinterpret_cast<uint32_t>(&USART3->RDR);
    DMA1_Stream1->M0AR = reinterpret_cast<uint32_t>(ring);
    DMA1_Stream1->NDTR = kRingSize;
    DMA1_Stream1->CR = (4u << DMA_SxCR_CHSEL_Pos) | DMA_SxCR_MINC | DMA_SxCR_CIRC |
                       DMA_SxCR_PL_1;
    DMA1_Stream1->CR |= DMA_SxCR_EN;
    USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NCF;
    USART3->CR3 |= USART_CR3_DMAR;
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

    uint32_t tail = 0;
    uint64_t frame_start = 0;
    for (;;) {
        if (USART3->ISR & (USART_ISR_ORE | USART_ISR_FE | USART_ISR_NE)) {
            USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NCF;
            stats.uart_errors++;
        }
        uint32_t head = (kRingSize - DMA1_Stream1->NDTR) % kRingSize;
        while (tail != head) {
            uint8_t byte = ring[tail];
            tail = (tail + 1) % kRingSize;
            if (byte == PROTO_SYNC0 && parser.state == 0) frame_start = bench_now();
            proto_event_t ev = proto_feed(&parser, byte, HAL_GetTick());
            if (ev == PROTO_BAD_CRC) { stats.crc_errors++; send_error(PROTO_ERR_CRC); }
            if (ev == PROTO_BAD_LENGTH) { stats.length_errors++; send_error(PROTO_ERR_LENGTH); }
            if (ev != PROTO_MESSAGE) continue;

            if (parser.type == MSG_PING && parser.len <= 64) {
                send(MSG_PONG, payload, parser.len);
            } else if (parser.type == MSG_STATS_REQ) {
                stats.timeouts = parser.timeouts;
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
