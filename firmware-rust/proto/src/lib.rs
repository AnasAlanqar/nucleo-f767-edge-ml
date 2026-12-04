//! Framed serial protocol (docs/PROTOCOL.md). `no_std` on the board; the same
//! code is built as a host shared library and run against host/tests, which use
//! the C ABI below (identical to firmware-c/include/proto.h).
#![cfg_attr(target_os = "none", no_std)]

pub const SYNC: [u8; 2] = [0xA5, 0x5A];
pub const MAX_PAYLOAD: usize = 9216;
pub const OVERHEAD: usize = 7;
pub const GAP_TIMEOUT_MS: u32 = 100;

pub mod msg {
    pub const PING: u8 = 0x01;
    pub const PONG: u8 = 0x02;
    pub const STATS_REQ: u8 = 0x20;
    pub const STATS: u8 = 0x21;
    pub const STATUS_REQ: u8 = 0x30;
    pub const STATUS: u8 = 0x31;
    pub const SET_RESULT: u8 = 0x32;
    pub const ERROR: u8 = 0x7F;
}

/// CRC-16/CCITT-FALSE, continuing from `crc` (start with 0xFFFF).
pub fn crc16(mut crc: u16, data: &[u8]) -> u16 {
    for &b in data {
        crc ^= u16::from(b) << 8;
        for _ in 0..8 {
            crc = if crc & 0x8000 != 0 { (crc << 1) ^ 0x1021 } else { crc << 1 };
        }
    }
    crc
}

#[derive(Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Event {
    None = 0,
    Message = 1,
    BadCrc = 2,
    BadLength = 3,
}

#[derive(Clone, Copy, Default, PartialEq, Eq)]
enum State {
    #[default]
    Sync0,
    Sync1,
    Type,
    Len0,
    Len1,
    Payload,
    Crc0,
    Crc1,
}

#[derive(Default)]
pub struct Parser {
    state: State,
    pub kind: u8,
    pub len: usize,
    got: usize,
    crc: u16,
    rx_crc: u16,
    last_ms: u32,
    pub timeouts: u32,
}

impl Parser {
    pub fn feed(&mut self, byte: u8, now_ms: u32, payload: &mut [u8]) -> Event {
        if self.state != State::Sync0 && now_ms.wrapping_sub(self.last_ms) > GAP_TIMEOUT_MS {
            self.state = State::Sync0;
            self.timeouts += 1;
        }
        self.last_ms = now_ms;
        match self.state {
            State::Sync0 => {
                if byte == SYNC[0] {
                    self.state = State::Sync1;
                }
            }
            State::Sync1 => {
                if byte == SYNC[1] {
                    self.state = State::Type;
                } else if byte != SYNC[0] {
                    self.state = State::Sync0;
                }
            }
            State::Type => {
                self.kind = byte;
                self.crc = crc16(0xFFFF, &[byte]);
                self.state = State::Len0;
            }
            State::Len0 => {
                self.len = usize::from(byte);
                self.crc = crc16(self.crc, &[byte]);
                self.state = State::Len1;
            }
            State::Len1 => {
                self.len |= usize::from(byte) << 8;
                self.crc = crc16(self.crc, &[byte]);
                self.got = 0;
                if self.len > payload.len() {
                    self.state = State::Sync0;
                    return Event::BadLength;
                }
                self.state = if self.len == 0 { State::Crc0 } else { State::Payload };
            }
            State::Payload => {
                payload[self.got] = byte;
                self.got += 1;
                self.crc = crc16(self.crc, &[byte]);
                if self.got == self.len {
                    self.state = State::Crc0;
                }
            }
            State::Crc0 => {
                self.rx_crc = u16::from(byte);
                self.state = State::Crc1;
            }
            State::Crc1 => {
                self.rx_crc |= u16::from(byte) << 8;
                self.state = State::Sync0;
                return if self.rx_crc == self.crc { Event::Message } else { Event::BadCrc };
            }
        }
        Event::None
    }
}

/// Writes a frame into `out` and returns its size. `out` must hold
/// `payload.len() + OVERHEAD` bytes.
pub fn encode(out: &mut [u8], kind: u8, payload: &[u8]) -> usize {
    let n = payload.len();
    out[..2].copy_from_slice(&SYNC);
    out[2] = kind;
    out[3..5].copy_from_slice(&(n as u16).to_le_bytes());
    out[5..5 + n].copy_from_slice(payload);
    let crc = crc16(0xFFFF, &out[2..5 + n]);
    out[5 + n..7 + n].copy_from_slice(&crc.to_le_bytes());
    n + OVERHEAD
}

/// C ABI used by the host tests only.
#[cfg(not(target_os = "none"))]
pub mod ffi {
    use super::*;

    pub struct Handle {
        parser: Parser,
        buf: Vec<u8>,
    }

    #[no_mangle]
    pub extern "C" fn rs_new(capacity: usize) -> *mut Handle {
        Box::into_raw(Box::new(Handle { parser: Parser::default(), buf: vec![0; capacity] }))
    }

    /// # Safety
    /// `h` must come from `rs_new` and not have been freed.
    #[no_mangle]
    pub unsafe extern "C" fn rs_feed(h: *mut Handle, byte: u8, now_ms: u32) -> u8 {
        let h = &mut *h;
        h.parser.feed(byte, now_ms, &mut h.buf) as u8
    }

    /// # Safety
    /// As `rs_feed`; `out` must hold the parser's capacity.
    #[no_mangle]
    pub unsafe extern "C" fn rs_message(h: *mut Handle, kind: *mut u8, out: *mut u8) -> usize {
        let h = &*h;
        *kind = h.parser.kind;
        std::ptr::copy_nonoverlapping(h.buf.as_ptr(), out, h.parser.len);
        h.parser.len
    }

    /// # Safety
    /// As `rs_feed`.
    #[no_mangle]
    pub unsafe extern "C" fn rs_timeouts(h: *mut Handle) -> u32 {
        (*h).parser.timeouts
    }

    #[no_mangle]
    pub extern "C" fn rs_crc16(crc: u16, data: *const u8, n: usize) -> u16 {
        crc16(crc, unsafe { std::slice::from_raw_parts(data, n) })
    }

    /// # Safety
    /// `out` must hold `n + OVERHEAD` bytes, `payload` `n` bytes.
    #[no_mangle]
    pub unsafe extern "C" fn rs_encode(out: *mut u8, kind: u8, payload: *const u8, n: u16) -> usize {
        let n = usize::from(n);
        encode(
            std::slice::from_raw_parts_mut(out, n + OVERHEAD),
            kind,
            std::slice::from_raw_parts(payload, n),
        )
    }
}
