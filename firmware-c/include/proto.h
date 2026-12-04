/* Framed serial protocol (docs/PROTOCOL.md). Portable C: no HAL, so the same
 * file is compiled and tested on the host. */
#ifndef PROTO_H
#define PROTO_H
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define PROTO_SYNC0 0xA5u
#define PROTO_SYNC1 0x5Au
#define PROTO_MAX_PAYLOAD 9216u
#define PROTO_OVERHEAD 7u            /* sync 2, type 1, len 2, crc 2 */
#define PROTO_GAP_TIMEOUT_MS 100u

enum {
    MSG_PING = 0x01, MSG_PONG = 0x02, MSG_FRAME = 0x10, MSG_RESULT = 0x11,
    MSG_STATS_REQ = 0x20, MSG_STATS = 0x21, MSG_ERROR = 0x7F
};
enum { PROTO_ERR_CRC = 1, PROTO_ERR_LENGTH = 2, PROTO_ERR_TYPE = 3 };

typedef enum {
    PROTO_NONE = 0, PROTO_MESSAGE, PROTO_BAD_CRC, PROTO_BAD_LENGTH
} proto_event_t;

typedef struct {
    uint8_t *payload;                /* caller's buffer */
    size_t capacity;
    uint8_t state, type;
    uint16_t len, got, crc, rx_crc;
    uint32_t last_ms;
    uint32_t timeouts;               /* partial frames dropped on a gap */
} proto_parser_t;

uint16_t proto_crc16(uint16_t crc, const uint8_t *data, size_t n); /* start 0xFFFF */
void proto_init(proto_parser_t *p, uint8_t *buf, size_t capacity);
/* Feed one byte received at time now_ms. */
proto_event_t proto_feed(proto_parser_t *p, uint8_t byte, uint32_t now_ms);
/* Writes a complete frame to out (len + PROTO_OVERHEAD bytes); returns size. */
size_t proto_encode(uint8_t *out, uint8_t type, const uint8_t *payload, uint16_t len);

#ifdef __cplusplus
}
#endif
#endif
