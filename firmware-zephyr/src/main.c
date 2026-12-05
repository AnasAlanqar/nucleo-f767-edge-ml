/* The person detector on Zephyr. Threads:
 *   rx        parses the serial protocol (bytes arrive by DMA)
 *   inference runs the network when a frame is complete
 *   control   wakes every 1 ms and records how late it was
 *   button    switches the control thread above or below inference
 * Frames and results are the same as in the bare-metal firmware, so
 * host/live_demo.py and train/eval_board.py work unchanged. */
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/drivers/gpio.h>
#include <zephyr/drivers/uart.h>
#include <zephyr/linker/section_tags.h>
#include <stm32_ll_bus.h>
#include <stm32f7xx.h>

#include "proto.h"
#include "net_own.h"
#include "net_own_data.h"

#define PRIO_RX         2
#define PRIO_INFERENCE  5
#define PRIO_HIGH       1   /* control above inference */
#define PRIO_LOW        7   /* control below inference */
#define PERIOD_US       1000

static const struct device *const uart = DEVICE_DT_GET(DT_NODELABEL(usart3));
static const struct gpio_dt_spec green = GPIO_DT_SPEC_GET(DT_ALIAS(led0), gpios);
static const struct gpio_dt_spec blue = GPIO_DT_SPEC_GET(DT_ALIAS(led1), gpios);
static const struct gpio_dt_spec red = GPIO_DT_SPEC_GET(DT_ALIAS(led2), gpios);
static const struct gpio_dt_spec button = GPIO_DT_SPEC_GET(DT_ALIAS(sw0), gpios);

K_SEM_DEFINE(frame_sem, 0, 1);
K_SEM_DEFINE(button_sem, 0, 1);
K_MUTEX_DEFINE(tx_lock);
K_TIMER_DEFINE(period_timer, NULL, NULL);

__dtcm_noinit_section static uint8_t __aligned(32) activations[AI_NET_OWN_DATA_ACTIVATIONS_SIZE];
static uint8_t payload[PROTO_MAX_PAYLOAD];
static uint8_t frame[PROTO_MAX_PAYLOAD];
static volatile bool inference_busy;
static volatile uint32_t rx_errors, frame_rx_cycles;

struct __packed result { uint32_t frame_no; int8_t not_person, person;
                         uint32_t rx_cycles, inference_cycles; };
struct __packed stats { uint32_t frames_ok, crc_errors, length_errors, type_errors, timeouts,
                        uart_errors, uptime_ms, sysclk_hz; };
/* Reply to a STATS_REQ with one payload byte (0: control high, 1: control low). */
struct __packed rt_stats { uint32_t control_above, periods, missed, max_late_cycles;
                           uint64_t sum_late_cycles; };
static struct stats stats;
static struct rt_stats rt = { .control_above = 1 };

static k_tid_t control_tid;

static void send(uint8_t type, const void *data, uint16_t len)
{
    static uint8_t tx[64 + PROTO_OVERHEAD];
    k_mutex_lock(&tx_lock, K_FOREVER);
    size_t n = proto_encode(tx, type, data, len);
    for (size_t i = 0; i < n; i++) {
        uart_poll_out(uart, tx[i]);
    }
    k_mutex_unlock(&tx_lock);
}

/* Bytes are moved by DMA1 stream 1 (channel 4, USART3_RX) into a circular buffer
 * in DTCM, which the data cache does not touch. One interrupt per byte was tried
 * first and lost bytes at 2 Mbaud. */
#define RX_SIZE 8192
__dtcm_noinit_section static volatile uint8_t rx_dma[RX_SIZE];

static void rx_dma_start(void)
{
    LL_AHB1_GRP1_EnableClock(LL_AHB1_GRP1_PERIPH_DMA1);
    DMA1_Stream1->CR = 0;
    while (DMA1_Stream1->CR & DMA_SxCR_EN) {
    }
    DMA1->LIFCR = 0x3DUL << 6;                              /* clear stream 1 flags */
    DMA1_Stream1->PAR = (uint32_t)&USART3->RDR;
    DMA1_Stream1->M0AR = (uint32_t)rx_dma;
    DMA1_Stream1->NDTR = RX_SIZE;
    DMA1_Stream1->CR = (4UL << DMA_SxCR_CHSEL_Pos) | DMA_SxCR_MINC | DMA_SxCR_CIRC;
    DMA1_Stream1->CR |= DMA_SxCR_EN;
    USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NCF;
    USART3->CR3 |= USART_CR3_DMAR;
}

static void set_mode(bool control_above)
{
    unsigned int key = irq_lock();
    k_thread_priority_set(control_tid, control_above ? PRIO_HIGH : PRIO_LOW);
    rt = (struct rt_stats){ .control_above = control_above };
    irq_unlock(key);
    gpio_pin_set_dt(&blue, !control_above);     /* blue on: control is below */
}

static void rx_thread(void *a, void *b, void *c)
{
    static proto_parser_t parser;
    uint32_t frame_start = 0;

    proto_init(&parser, payload, sizeof(payload));
    rx_dma_start();
    uint32_t tail = 0, head = 0;
    for (;;) {
        if (tail == head) {
            head = (RX_SIZE - DMA1_Stream1->NDTR) % RX_SIZE;
            if (tail != head) {
                /* The counter can move before the byte has landed in memory. */
                k_busy_wait(2);
                __DSB();
                continue;
            }
            if (USART3->ISR & (USART_ISR_ORE | USART_ISR_FE | USART_ISR_NE)) {
                USART3->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NCF;
                rx_errors++;
            }
            k_msleep(1);                        /* 200 bytes arrive per ms at most */
            continue;
        }
        uint8_t byte = rx_dma[tail];
        tail = (tail + 1) % RX_SIZE;
        proto_event_t ev = proto_feed(&parser, byte, k_uptime_get_32());
        if (byte == PROTO_SYNC0 && parser.state == 1) {
            frame_start = k_cycle_get_32();
        }
        if (ev == PROTO_BAD_CRC) {
            uint8_t code = PROTO_ERR_CRC;
            stats.crc_errors++;
            send(MSG_ERROR, &code, 1);
        }
        if (ev == PROTO_BAD_LENGTH) {
            uint8_t code = PROTO_ERR_LENGTH;
            stats.length_errors++;
            send(MSG_ERROR, &code, 1);
        }
        if (ev != PROTO_MESSAGE) {
            continue;
        }
        if (parser.type == MSG_PING && parser.len <= 64) {
            send(MSG_PONG, payload, parser.len);
        } else if (parser.type == MSG_STATS_REQ && parser.len == 0) {
            stats.timeouts = parser.timeouts;
            stats.uart_errors = rx_errors;
            stats.uptime_ms = k_uptime_get_32();
            stats.sysclk_hz = sys_clock_hw_cycles_per_sec();
            send(MSG_STATS, &stats, sizeof(stats));
        } else if (parser.type == MSG_STATS_REQ && parser.len == 1) {
            struct rt_stats copy = rt;
            send(MSG_STATS, &copy, sizeof(copy));
            set_mode(payload[0] == 0);          /* also restarts the counters */
        } else if (parser.type == MSG_FRAME && parser.len == PROTO_MAX_PAYLOAD &&
                   !inference_busy) {
            memcpy(frame, payload, sizeof(frame));
            frame_rx_cycles = k_cycle_get_32() - frame_start;
            inference_busy = true;
            k_sem_give(&frame_sem);
        } else {
            uint8_t code = PROTO_ERR_TYPE;
            stats.type_errors++;
            send(MSG_ERROR, &code, 1);
        }
    }
}

static void inference_thread(void *a, void *b, void *c)
{
    ai_handle net = AI_HANDLE_NULL;
    const ai_handle acts[] = { activations };

    LL_AHB1_GRP1_EnableClock(LL_AHB1_GRP1_PERIPH_CRC);      /* the ST runtime requires it */
    if (ai_net_own_create_and_init(&net, acts, NULL).type != AI_ERROR_NONE) {
        k_panic();
    }
    ai_buffer *in = ai_net_own_inputs_get(net, NULL);
    ai_buffer *out = ai_net_own_outputs_get(net, NULL);
    BUILD_ASSERT(AI_NET_OWN_IN_1_SIZE == PROTO_MAX_PAYLOAD, "input size");

    for (;;) {
        k_sem_take(&frame_sem, K_FOREVER);
        for (uint32_t i = 0; i < PROTO_MAX_PAYLOAD; i++) {
            ((int8_t *)in[0].data)[i] = (int8_t)(frame[i] - 128);
        }
        uint32_t start = k_cycle_get_32();
        if (ai_net_own_run(net, in, out) != 1) {
            k_panic();
        }
        struct result r = {
            .inference_cycles = k_cycle_get_32() - start,
            .rx_cycles = frame_rx_cycles,
            .frame_no = ++stats.frames_ok,
            .not_person = ((const int8_t *)out[0].data)[0],
            .person = ((const int8_t *)out[0].data)[1],
        };
        gpio_pin_set_dt(&green, r.person > r.not_person);
        gpio_pin_set_dt(&red, r.person <= r.not_person);
        inference_busy = false;
        send(MSG_RESULT, &r, sizeof(r));
    }
}

/* Stands in for a real-time job such as a motor control loop. */
static void control_thread(void *a, void *b, void *c)
{
    const uint32_t period = sys_clock_hw_cycles_per_sec() / (1000000 / PERIOD_US);

    k_timer_start(&period_timer, K_USEC(PERIOD_US), K_USEC(PERIOD_US));
    k_timer_status_sync(&period_timer);
    uint32_t ideal = k_cycle_get_32();
    for (;;) {
        uint32_t expired = k_timer_status_sync(&period_timer);
        uint32_t now = k_cycle_get_32();
        ideal += expired * period;
        /* Time since the period this wake-up should have served. */
        int32_t late = (int32_t)(now - ideal) + (int32_t)((expired - 1) * period);
        if (late < 0) {
            ideal = now;
            late = 0;
        }
        unsigned int key = irq_lock();
        rt.periods += expired;
        rt.missed += expired - 1;
        rt.sum_late_cycles += late;
        rt.max_late_cycles = MAX(rt.max_late_cycles, (uint32_t)late);
        irq_unlock(key);
    }
}

static void button_pressed(const struct device *port, struct gpio_callback *cb, uint32_t pins)
{
    k_sem_give(&button_sem);
}

static void button_thread(void *a, void *b, void *c)
{
    static struct gpio_callback cb;

    gpio_pin_configure_dt(&button, GPIO_INPUT);
    gpio_init_callback(&cb, button_pressed, BIT(button.pin));
    gpio_add_callback_dt(&button, &cb);
    gpio_pin_interrupt_configure_dt(&button, GPIO_INT_EDGE_TO_ACTIVE);
    for (;;) {
        k_sem_take(&button_sem, K_FOREVER);
        set_mode(!rt.control_above);
        k_msleep(200);                          /* debounce */
        k_sem_reset(&button_sem);
    }
}

K_THREAD_DEFINE(rx_id, 2048, rx_thread, NULL, NULL, NULL, PRIO_RX, 0, 0);
K_THREAD_DEFINE(inference_id, 8192, inference_thread, NULL, NULL, NULL, PRIO_INFERENCE, K_FP_REGS, 0);
K_THREAD_DEFINE(control_id, 1024, control_thread, NULL, NULL, NULL, PRIO_HIGH, 0, 0);
K_THREAD_DEFINE(button_id, 1024, button_thread, NULL, NULL, NULL, 4, 0, 0);

int main(void)
{
    control_tid = control_id;
    gpio_pin_configure_dt(&green, GPIO_OUTPUT_INACTIVE);
    gpio_pin_configure_dt(&blue, GPIO_OUTPUT_INACTIVE);
    gpio_pin_configure_dt(&red, GPIO_OUTPUT_INACTIVE);
    return 0;
}
