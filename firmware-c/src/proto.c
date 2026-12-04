#include "proto.h"
#include <string.h>

enum { S_SYNC0, S_SYNC1, S_TYPE, S_LEN0, S_LEN1, S_PAYLOAD, S_CRC0, S_CRC1 };

/* CRC-16/CCITT-FALSE: poly 0x1021, init 0xFFFF, no reflection, no final xor. */
uint16_t proto_crc16(uint16_t crc, const uint8_t *data, size_t n)
{
    while (n--) {
        crc ^= (uint16_t)(*data++) << 8;
        for (int i = 0; i < 8; i++)
            crc = (crc & 0x8000) ? (uint16_t)((crc << 1) ^ 0x1021) : (uint16_t)(crc << 1);
    }
    return crc;
}

void proto_init(proto_parser_t *p, uint8_t *buf, size_t capacity)
{
    memset(p, 0, sizeof(*p));
    p->payload = buf;
    p->capacity = capacity;
}

proto_event_t proto_feed(proto_parser_t *p, uint8_t byte, uint32_t now_ms)
{
    if (p->state != S_SYNC0 && now_ms - p->last_ms > PROTO_GAP_TIMEOUT_MS) {
        p->state = S_SYNC0;
        p->timeouts++;
    }
    p->last_ms = now_ms;

    switch (p->state) {
    case S_SYNC0:
        if (byte == PROTO_SYNC0) p->state = S_SYNC1;
        break;
    case S_SYNC1:
        if (byte == PROTO_SYNC1) p->state = S_TYPE;
        else if (byte != PROTO_SYNC0) p->state = S_SYNC0;
        break;
    case S_TYPE:
        p->type = byte;
        p->crc = proto_crc16(0xFFFF, &byte, 1);
        p->state = S_LEN0;
        break;
    case S_LEN0:
        p->len = byte;
        p->crc = proto_crc16(p->crc, &byte, 1);
        p->state = S_LEN1;
        break;
    case S_LEN1:
        p->len |= (uint16_t)(byte << 8);
        p->crc = proto_crc16(p->crc, &byte, 1);
        p->got = 0;
        if (p->len > p->capacity) { p->state = S_SYNC0; return PROTO_BAD_LENGTH; }
        p->state = p->len ? S_PAYLOAD : S_CRC0;
        break;
    case S_PAYLOAD:
        p->payload[p->got++] = byte;
        p->crc = proto_crc16(p->crc, &byte, 1);
        if (p->got == p->len) p->state = S_CRC0;
        break;
    case S_CRC0:
        p->rx_crc = byte;
        p->state = S_CRC1;
        break;
    default:
        p->rx_crc |= (uint16_t)(byte << 8);
        p->state = S_SYNC0;
        return p->rx_crc == p->crc ? PROTO_MESSAGE : PROTO_BAD_CRC;
    }
    return PROTO_NONE;
}

size_t proto_encode(uint8_t *out, uint8_t type, const uint8_t *payload, uint16_t len)
{
    out[0] = PROTO_SYNC0;
    out[1] = PROTO_SYNC1;
    out[2] = type;
    out[3] = (uint8_t)len;
    out[4] = (uint8_t)(len >> 8);
    if (len) memcpy(out + 5, payload, len);
    uint16_t crc = proto_crc16(0xFFFF, out + 2, (size_t)len + 3);
    out[5 + len] = (uint8_t)crc;
    out[6 + len] = (uint8_t)(crc >> 8);
    return (size_t)len + PROTO_OVERHEAD;
}
