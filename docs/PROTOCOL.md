# Serial protocol

USART3 / ST-LINK VCP, 8N1. Live firmware default baud: 2 000 000.

| Field | Bytes | Notes |
|---|---|---|
| sync | 2 | `A5 5A` |
| type | 1 | |
| length | 2 | payload length, little endian, at most 9216 |
| payload | length | |
| crc | 2 | CRC-16/CCITT-FALSE over type, length, payload; little endian. Check value of `123456789` is `0x29B1` |

| Type | Name | Direction | Payload |
|---|---|---|---|
| 0x01 | PING | to board | up to 64 bytes |
| 0x02 | PONG | to host | echo of PING |
| 0x10 | FRAME | to board | 9216 bytes, 96x96 8-bit grayscale (board subtracts 128) |
| 0x11 | RESULT | to host | `<IbbII`: frame_no, not_person, person (int8 outputs), rx_cycles, inference_cycles |
| 0x20 | STATS_REQ | to board | empty |
| 0x21 | STATS | to host | 8 x u32: frames_ok, crc_errors, length_errors, type_errors, timeouts, uart_errors, uptime_ms, sysclk_hz |
| 0x30 | STATUS_REQ | to board (Rust) | empty |
| 0x31 | STATUS | to host (Rust) | `<IiIIiiI`: uptime_ms, die_temp_millic, rng, button_presses, last_not_person, last_person, results_received |
| 0x32 | SET_RESULT | to board (Rust) | `<bb>`: not_person, person; answered with STATUS |
| 0x7F | ERROR | to host | u8: 1 bad CRC, 2 bad length, 3 bad type |

## Errors and recovery
- Stop and wait: the host sends one request and waits for one reply.
- Bad CRC or length: the receiver drops the frame, reports ERROR and hunts for the next sync.
- A gap above 100 ms inside a frame makes the board drop the partial frame (checked when
  the next byte arrives). After a failed frame the host waits 150 ms before sending again.

The C live firmware implements FRAME/RESULT; the Rust firmware has no inference and
implements STATUS/SET_RESULT instead (it replaces the Ethernet dashboard while no
cable is available). Both implement PING and STATS. The Rust firmware runs at
921600 baud.
