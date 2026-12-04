"""Host side of the framed serial protocol (docs/PROTOCOL.md)."""
import struct
import time

SYNC = b"\xa5\x5a"
MAX_PAYLOAD = 9216
PING, PONG, FRAME, RESULT, STATS_REQ, STATS, ERROR = 0x01, 0x02, 0x10, 0x11, 0x20, 0x21, 0x7F
RESULT_FMT = "<IbbII"       # frame_no, not_person, person, rx_cycles, inference_cycles
STATS_FMT = "<8I"
STATUS_REQ, STATUS, SET_RESULT = 0x30, 0x31, 0x32      # Rust firmware only
STATUS_FMT = "<IiIIiiI"
STATUS_FIELDS = ("uptime_ms", "die_temp_millic", "rng", "button_presses",
                 "last_not_person", "last_person", "results_received")
STATS_FIELDS = ("frames_ok", "crc_errors", "length_errors", "type_errors", "timeouts",
                "uart_errors", "uptime_ms", "sysclk_hz")


def crc16(data, crc=0xFFFF):
    """CRC-16/CCITT-FALSE."""
    for byte in data:
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021 if crc & 0x8000 else crc << 1) & 0xFFFF
    return crc


def encode(msg_type, payload=b""):
    body = struct.pack("<BH", msg_type, len(payload)) + payload
    return SYNC + body + struct.pack("<H", crc16(body))


class Decoder:
    """Incremental decoder. Skips noise (such as the boot banner) and resyncs."""

    def __init__(self, max_payload=MAX_PAYLOAD):
        self.buf = bytearray()
        self.max_payload = max_payload
        self.crc_errors = 0
        self.length_errors = 0

    def feed(self, data):
        self.buf += data
        out = []
        while True:
            start = self.buf.find(SYNC)
            if start < 0:
                del self.buf[:-1]
                return out
            del self.buf[:start]
            if len(self.buf) < 5:
                return out
            msg_type, length = struct.unpack_from("<BH", self.buf, 2)
            if length > self.max_payload:
                self.length_errors += 1
                del self.buf[:2]
                continue
            if len(self.buf) < length + 7:
                return out
            (crc,) = struct.unpack_from("<H", self.buf, 5 + length)
            if crc != crc16(self.buf[2:5 + length]):
                self.crc_errors += 1
                del self.buf[:2]
                continue
            out.append((msg_type, bytes(self.buf[5:5 + length])))
            del self.buf[:length + 7]


class Link:
    """Request/response over an open pyserial port."""

    def __init__(self, ser):
        self.ser = ser
        self.decoder = Decoder()
        self.queue = []

    def send(self, msg_type, payload=b""):
        self.ser.write(encode(msg_type, payload))

    def receive(self, timeout=1.0):
        """Next (type, payload), or None after timeout seconds."""
        end = time.monotonic() + timeout
        while not self.queue:
            if time.monotonic() > end:
                return None
            self.queue += self.decoder.feed(self.ser.read(self.ser.in_waiting or 1))
        return self.queue.pop(0)

    def request(self, msg_type, payload, reply, timeout=1.0):
        """Send and wait for `reply`. Returns its payload, or None on error/timeout."""
        self.queue.clear()
        self.ser.reset_input_buffer()
        self.decoder.buf.clear()
        self.send(msg_type, payload)
        msg = self.receive(timeout)
        return msg[1] if msg and msg[0] == reply else None

    def stats(self):
        data = self.request(STATS_REQ, b"", STATS)
        return None if data is None else dict(zip(STATS_FIELDS, struct.unpack(STATS_FMT, data)))

    def status(self, result=None):
        """Dashboard data; with result=(not_person, person) stores it first."""
        kind, payload = (STATUS_REQ, b"") if result is None else (
            SET_RESULT, struct.pack("<bb", *result))
        data = self.request(kind, payload, STATUS)
        return None if data is None else dict(zip(STATUS_FIELDS, struct.unpack(STATUS_FMT, data)))
