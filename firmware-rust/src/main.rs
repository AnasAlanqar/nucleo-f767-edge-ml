//! Phase 5: the bring-up features and the serial protocol in async Rust.
#![no_std]
#![no_main]

use core::fmt::Write as _;
use core::sync::atomic::{AtomicU32, Ordering};

use defmt_rtt as _;
use embassy_executor::Spawner;
use embassy_stm32::adc::{Adc, SampleTime};
use embassy_stm32::exti::{self, ExtiInput};
use embassy_stm32::gpio::{Level, Output, Pull, Speed};
use embassy_stm32::mode::Async;
use embassy_stm32::peripherals;
use embassy_stm32::rng::{self, Rng};
use embassy_stm32::time::Hertz;
use embassy_stm32::usart::{self, Uart};
use embassy_stm32::{bind_interrupts, dma, interrupt};
use embassy_time::{Instant, Timer};
use panic_probe as _;
use proto::{msg, Event, Parser, MAX_PAYLOAD};
use static_cell::StaticCell;

const BAUD: u32 = 921_600;
// Factory calibration words (same addresses as the CMSIS header).
const VREFINT_CAL: *const u16 = 0x1FF0_F44A as *const u16;
const TS_CAL1: *const u16 = 0x1FF0_F44C as *const u16;
const TS_CAL2: *const u16 = 0x1FF0_F44E as *const u16;

bind_interrupts!(struct Irqs {
    USART3 => usart::InterruptHandler<peripherals::USART3>;
    DMA1_STREAM1 => dma::InterruptHandler<peripherals::DMA1_CH1>;
    DMA1_STREAM3 => dma::InterruptHandler<peripherals::DMA1_CH3>;
    RNG => rng::InterruptHandler<peripherals::RNG>;
    EXTI15_10 => exti::InterruptHandler<interrupt::typelevel::EXTI15_10>;
});

static BUTTON_PRESSES: AtomicU32 = AtomicU32::new(0);

#[embassy_executor::task]
async fn heartbeat(mut led: Output<'static>) {
    loop {
        led.toggle();
        Timer::after_millis(500).await;
    }
}

#[embassy_executor::task]
async fn button(mut pin: ExtiInput<'static, Async>, mut led: Output<'static>) {
    loop {
        pin.wait_for_rising_edge().await;
        Timer::after_millis(20).await; // debounce
        if pin.is_high() {
            BUTTON_PRESSES.fetch_add(1, Ordering::Relaxed);
            led.toggle();
            pin.wait_for_low().await;
            Timer::after_millis(20).await;
        }
    }
}

fn clock_config() -> embassy_stm32::Config {
    use embassy_stm32::rcc::*;
    let mut c = embassy_stm32::Config::default();
    c.rcc.hse = Some(Hse { freq: Hertz(8_000_000), mode: HseMode::Bypass });
    c.rcc.pll_src = PllSource::HSE;
    c.rcc.pll = Some(Pll {
        prediv: PllPreDiv::DIV4,
        mul: PllMul::MUL216,
        divp: Some(PllPDiv::DIV2), // 216 MHz
        divq: Some(PllQDiv::DIV9), // 48 MHz for the RNG
        divr: None,
    });
    c.rcc.sys = Sysclk::PLL1_P;
    c.rcc.ahb_pre = AHBPrescaler::DIV1;
    c.rcc.apb1_pre = APBPrescaler::DIV4;
    c.rcc.apb2_pre = APBPrescaler::DIV2;
    c.rcc.mux.clk48sel = mux::Clk48sel::PLL1_Q;
    c
}

/// Fixed-size text buffer for the boot banner.
struct Text {
    buf: [u8; 256],
    len: usize,
}

impl core::fmt::Write for Text {
    fn write_str(&mut self, s: &str) -> core::fmt::Result {
        let end = self.len + s.len();
        self.buf.get_mut(self.len..end).ok_or(core::fmt::Error)?.copy_from_slice(s.as_bytes());
        self.len = end;
        Ok(())
    }
}

fn die_temp_millic(adc: &mut Adc<'static, peripherals::ADC1>) -> i32 {
    let mut vref = adc.enable_vrefint();
    let mut temp = adc.enable_temperature();
    cortex_m::asm::delay(216 * 20); // sensor start-up, > 10 us
    let mut sum_v = 0u32;
    let mut sum_t = 0u32;
    for _ in 0..16 {
        sum_v += u32::from(adc.blocking_read(&mut vref, SampleTime::CYCLES480));
        sum_t += u32::from(adc.blocking_read(&mut temp, SampleTime::CYCLES480));
    }
    // SAFETY: read-only factory data in system memory.
    let (vcal, cal1, cal2) = unsafe {
        (VREFINT_CAL.read_volatile(), TS_CAL1.read_volatile(), TS_CAL2.read_volatile())
    };
    let scaled = (sum_t as f32 / 16.0) * f32::from(vcal) / (sum_v as f32 / 16.0);
    let c = 30.0 + (scaled - f32::from(cal1)) * 80.0 / (f32::from(cal2) - f32::from(cal1));
    (c * 1000.0) as i32
}

#[derive(Default)]
struct Counters {
    frames_ok: u32,
    crc_errors: u32,
    length_errors: u32,
    type_errors: u32,
    uart_errors: u32,
}

fn words<const N: usize>(out: &mut [u8], v: [u32; N]) -> usize {
    for (chunk, w) in out.chunks_exact_mut(4).zip(v) {
        chunk.copy_from_slice(&w.to_le_bytes());
    }
    N * 4
}

#[embassy_executor::main]
async fn main(spawner: Spawner) {
    let mut core = unwrap_core();
    core.SCB.enable_icache();
    core.SCB.enable_dcache(&mut core.CPUID);
    // ART and prefetch act only on ITCM-interface fetches; enabled as in C.
    embassy_stm32::pac::FLASH.acr().modify(|w| {
        w.set_arten(true);
        w.set_prften(true);
    });
    let p = embassy_stm32::init(clock_config());
    let sysclk = embassy_stm32::rcc::clocks(&p.RCC).sys.to_hertz().map_or(0, |h| h.0);

    core.DCB.enable_trace();
    cortex_m::peripheral::DWT::unlock();
    core.DWT.enable_cycle_counter();

    spawner.spawn(heartbeat(Output::new(p.PB0, Level::Low, Speed::Low)).unwrap());
    spawner.spawn(
        button(
            ExtiInput::new(p.PC13, p.EXTI13, Pull::None, Irqs),
            Output::new(p.PB7, Level::Low, Speed::Low),
        )
        .unwrap(),
    );
    let _red = Output::new(p.PB14, Level::Low, Speed::Low);

    let mut rng = Rng::new(p.RNG, Irqs);
    let mut adc = Adc::new(p.ADC1);

    let mut config = usart::Config::default();
    config.baudrate = BAUD;
    let uart = Uart::new(p.USART3, p.PD9, p.PD8, p.DMA1_CH3, p.DMA1_CH1, Irqs, config).unwrap();
    let (mut tx, rx) = uart.split();

    // DMA buffers must be in DTCM (never cached).
    static RING: StaticCell<[u8; 4096]> = StaticCell::new();
    static PAYLOAD: StaticCell<[u8; MAX_PAYLOAD]> = StaticCell::new();
    static TX: StaticCell<[u8; 256]> = StaticCell::new();
    let ring = RING.init([0; 4096]);
    let payload = PAYLOAD.init([0; MAX_PAYLOAD]);
    let out = TX.init([0; 256]);
    defmt::assert!((ring.as_ptr() as usize) < 0x2002_0000);
    defmt::assert!((out.as_ptr() as usize) < 0x2002_0000);
    let mut rx = rx.into_ring_buffered(ring);

    // Let the probe that reset us detach before measuring.
    let boot = Instant::now();
    while boot.elapsed().as_millis() < 3000 {}
    // Busy-wait on purpose: CYCCNT stops while the executor sleeps.
    let c0 = cortex_m::peripheral::DWT::cycle_count();
    let start = Instant::now();
    while start.elapsed().as_millis() < 1000 {}
    let cycles = cortex_m::peripheral::DWT::cycle_count().wrapping_sub(c0);

    let mut text = Text { buf: [0; 256], len: 0 };
    let _ = write!(
        text,
        "\r\n=== BOOT rust ===\r\nsysclk_hz={} dwt_cycles_per_timer_s={}\r\n\
         die_temp_c={:.1} rng={:08X} git={}\r\n",
        sysclk,
        cycles,
        die_temp_millic(&mut adc) as f32 / 1000.0,
        rng.next_u32(),
        env!("GIT_HASH"),
    );
    out[..text.len].copy_from_slice(&text.buf[..text.len]);
    let _ = tx.write(&out[..text.len]).await;

    let mut parser = Parser::default();
    let mut n = Counters::default();
    let mut last: Option<(i8, i8)> = None;
    let mut results = 0u32;
    let mut chunk = [0u8; 512];
    loop {
        let got = match rx.read(&mut chunk).await {
            Ok(got) => got,
            Err(_) => {
                n.uart_errors += 1;
                continue;
            }
        };
        let now = Instant::now().as_millis() as u32;
        for &byte in &chunk[..got] {
            let event = parser.feed(byte, now, payload);
            let mut body = [0u8; 64];
            let (kind, len) = match event {
                Event::None => continue,
                Event::BadCrc => {
                    n.crc_errors += 1;
                    body[0] = 1;
                    (msg::ERROR, 1)
                }
                Event::BadLength => {
                    n.length_errors += 1;
                    body[0] = 2;
                    (msg::ERROR, 1)
                }
                Event::Message => match parser.kind {
                    msg::PING if parser.len <= 64 => {
                        body[..parser.len].copy_from_slice(&payload[..parser.len]);
                        n.frames_ok += 1;
                        (msg::PONG, parser.len)
                    }
                    msg::STATS_REQ => {
                        let v = [
                            n.frames_ok,
                            n.crc_errors,
                            n.length_errors,
                            n.type_errors,
                            parser.timeouts,
                            n.uart_errors,
                            Instant::now().as_millis() as u32,
                            sysclk,
                        ];
                        (msg::STATS, words(&mut body, v))
                    }
                    kind @ (msg::STATUS_REQ | msg::SET_RESULT) => {
                        if kind == msg::SET_RESULT && parser.len == 2 {
                            last = Some((payload[0] as i8, payload[1] as i8));
                            results += 1;
                        }
                        let (no, yes) = last.unwrap_or((0, 0));
                        let v = [
                            Instant::now().as_millis() as u32,
                            die_temp_millic(&mut adc) as u32,
                            rng.next_u32(),
                            BUTTON_PRESSES.load(Ordering::Relaxed),
                            i32::from(no) as u32,
                            i32::from(yes) as u32,
                            results,
                        ];
                        (msg::STATUS, words(&mut body, v))
                    }
                    _ => {
                        n.type_errors += 1;
                        body[0] = 3;
                        (msg::ERROR, 1)
                    }
                },
            };
            let size = proto::encode(out, kind, &body[..len]);
            let _ = tx.write(&out[..size]).await;
        }
    }
}

fn unwrap_core() -> cortex_m::Peripherals {
    // Taken once, before anything else touches the core peripherals.
    defmt::unwrap!(cortex_m::Peripherals::take())
}
