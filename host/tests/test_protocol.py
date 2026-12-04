"""Protocol tests for the Python side and the firmware's C parser (built with gcc)."""
import ctypes
import pathlib
import random
import subprocess
import sys

import pytest

HOST = pathlib.Path(__file__).resolve().parents[1]
FW = HOST.parent / "firmware-c"
sys.path.insert(0, str(HOST))
import protocol as p  # noqa: E402


class Parser(ctypes.Structure):
    _fields_ = [("payload", ctypes.c_void_p), ("capacity", ctypes.c_size_t),
                ("state", ctypes.c_uint8), ("type", ctypes.c_uint8),
                ("len", ctypes.c_uint16), ("got", ctypes.c_uint16),
                ("crc", ctypes.c_uint16), ("rx_crc", ctypes.c_uint16),
                ("last_ms", ctypes.c_uint32), ("timeouts", ctypes.c_uint32)]


@pytest.fixture(scope="session")
def lib(tmp_path_factory):
    so = tmp_path_factory.mktemp("c") / "proto.so"
    subprocess.run(["gcc", "-shared", "-fPIC", "-Wall", "-Werror", "-I", FW / "include",
                    FW / "src" / "proto.c", "-o", so], check=True)
    lib = ctypes.CDLL(str(so))
    lib.proto_crc16.restype = ctypes.c_uint16
    lib.proto_crc16.argtypes = [ctypes.c_uint16, ctypes.c_char_p, ctypes.c_size_t]
    lib.proto_encode.restype = ctypes.c_size_t
    return lib


class CDecoder:
    def __init__(self, lib):
        self.lib, self.buf, self.s = lib, ctypes.create_string_buffer(p.MAX_PAYLOAD), Parser()
        lib.proto_init(ctypes.byref(self.s), self.buf, ctypes.c_size_t(p.MAX_PAYLOAD))
        self.crc_errors = self.length_errors = 0

    def feed(self, data, now=0):
        out = []
        for b in data:
            ev = self.lib.proto_feed(ctypes.byref(self.s), ctypes.c_uint8(b), ctypes.c_uint32(now))
            if ev == 1:
                out.append((self.s.type, self.buf.raw[:self.s.len]))
            self.crc_errors += ev == 2
            self.length_errors += ev == 3
        return out


@pytest.fixture(scope="session")
def rustlib():
    """The firmware's Rust parser, built for the host."""
    root = HOST.parent / "firmware-rust"
    target = "x86_64-unknown-linux-gnu"
    subprocess.run(["cargo", "rustc", "--quiet", "--release", "-p", "proto", "--target", target,
                    "--crate-type", "cdylib"], cwd=root, check=True)
    lib = ctypes.CDLL(str(root / "target" / target / "release" / "libproto.so"))
    lib.rs_new.restype = ctypes.c_void_p
    lib.rs_new.argtypes = [ctypes.c_size_t]
    lib.rs_feed.argtypes = [ctypes.c_void_p, ctypes.c_uint8, ctypes.c_uint32]
    lib.rs_message.restype = ctypes.c_size_t
    lib.rs_message.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
    lib.rs_timeouts.argtypes = [ctypes.c_void_p]
    lib.rs_crc16.restype = ctypes.c_uint16
    lib.rs_crc16.argtypes = [ctypes.c_uint16, ctypes.c_char_p, ctypes.c_size_t]
    lib.rs_encode.restype = ctypes.c_size_t
    lib.rs_encode.argtypes = [ctypes.c_char_p, ctypes.c_uint8, ctypes.c_char_p, ctypes.c_uint16]
    return lib


class RustDecoder:
    def __init__(self, lib):
        self.lib, self.h = lib, lib.rs_new(p.MAX_PAYLOAD)
        self.crc_errors = self.length_errors = 0

    def feed(self, data, now=0):
        out = []
        kind = ctypes.c_uint8()
        buf = ctypes.create_string_buffer(p.MAX_PAYLOAD)
        for b in data:
            ev = self.lib.rs_feed(self.h, b, now) & 0xFF
            if ev == 1:
                n = self.lib.rs_message(self.h, ctypes.byref(kind), buf)
                out.append((kind.value, buf.raw[:n]))
            self.crc_errors += ev == 2
            self.length_errors += ev == 3
        return out

    @property
    def timeouts(self):
        return self.lib.rs_timeouts(self.h)


@pytest.fixture(params=["python", "c", "rust"])
def decoder(request):
    if request.param == "python":
        return p.Decoder()
    if request.param == "c":
        return CDecoder(request.getfixturevalue("lib"))
    return RustDecoder(request.getfixturevalue("rustlib"))


def test_rust_check_value_and_encoding(rustlib):
    assert rustlib.rs_crc16(0xFFFF, b"123456789", 9) == 0x29B1
    payload = random.Random(1).randbytes(100)
    out = ctypes.create_string_buffer(200)
    n = rustlib.rs_encode(out, p.RESULT, payload, 100)
    assert out.raw[:n] == p.encode(p.RESULT, payload)


def test_rust_parser_drops_truncated_frame_after_gap(rustlib):
    d = RustDecoder(rustlib)
    d.feed(p.encode(p.FRAME, bytes(500))[:100], now=0)
    assert d.feed(p.encode(p.PING, b"z"), now=500) == [(p.PING, b"z")]
    assert d.timeouts == 1


def test_check_value(lib):
    assert p.crc16(b"123456789") == 0x29B1
    assert lib.proto_crc16(0xFFFF, b"123456789", 9) == 0x29B1


@pytest.mark.parametrize("length", [0, 1, 64, 9216])
def test_roundtrip(decoder, length):
    payload = random.Random(length).randbytes(length)
    assert decoder.feed(p.encode(p.FRAME, payload)) == [(p.FRAME, payload)]


def test_c_and_python_encode_identically(lib):
    payload = random.Random(1).randbytes(100)
    out = ctypes.create_string_buffer(200)
    n = lib.proto_encode(out, p.RESULT, payload, 100)
    assert out.raw[:n] == p.encode(p.RESULT, payload)


def test_noise_then_frame(decoder):
    assert decoder.feed(b"boot text\r\n\xa5\xa5" + p.encode(p.PING, b"x")[1:]) == [(p.PING, b"x")]


def test_corrupt_then_recover(decoder):
    bad = bytearray(p.encode(p.PING, b"hello"))
    bad[6] ^= 0xFF
    assert decoder.feed(bytes(bad)) == []
    assert decoder.crc_errors == 1
    assert decoder.feed(p.encode(p.PING, b"ok")) == [(p.PING, b"ok")]


def test_oversize_length_rejected(decoder):
    assert decoder.feed(b"\xa5\x5a\x10\xff\xff") == []
    assert decoder.length_errors == 1
    assert decoder.feed(p.encode(p.PING)) == [(p.PING, b"")]


def test_c_parser_drops_truncated_frame_after_gap(lib):
    d = CDecoder(lib)
    d.feed(p.encode(p.FRAME, bytes(500))[:100], now=0)
    assert d.feed(p.encode(p.PING, b"z"), now=500) == [(p.PING, b"z")]
    assert d.s.timeouts == 1
