//! Phase 6, Rust side. Safe, scalar Rust: no intrinsics, no `unsafe` in the
//! kernels. Two styles: "indexed" mirrors the C loops (bounds checks stay
//! unless the compiler proves them away); "iter" uses iterators.
#![no_std]
#![no_main]

use core::fmt::Write;
use core::hint::black_box;

use defmt_rtt as _;
use embassy_stm32::time::Hertz;
use embassy_stm32::usart::{self, UartTx};
use embassy_stm32::mode::Blocking;
use panic_probe as _;

const N_MAT: usize = 64;
const N_TAPS: usize = 64;
const N_SAMPLES: usize = 256;
const N_FFT: usize = 256;
const RUNS: usize = 101;
const WARMUP: usize = 5;

macro_rules! vector {
    ($name:literal) => {
        include_bytes!(concat!("../../../bench/vectors/", $name, ".bin"))
    };
}

#[inline(never)]
fn matmul_indexed(a: &[i8], b: &[i8], c: &mut [i32]) {
    for i in 0..N_MAT {
        for j in 0..N_MAT {
            let mut acc = 0i32;
            for k in 0..N_MAT {
                acc += i32::from(a[i * N_MAT + k]) * i32::from(b[k * N_MAT + j]);
            }
            c[i * N_MAT + j] = acc;
        }
    }
}

#[inline(never)]
fn matmul_iter(a: &[i8], b: &[i8], c: &mut [i32]) {
    for (row, out) in a.chunks_exact(N_MAT).zip(c.chunks_exact_mut(N_MAT)) {
        for (j, o) in out.iter_mut().enumerate() {
            *o = row
                .iter()
                .zip(b[j..].iter().step_by(N_MAT))
                .fold(0i32, |acc, (&x, &y)| acc + i32::from(x) * i32::from(y));
        }
    }
}

#[inline(never)]
fn fir_indexed(h: &[i16], x: &[i16], y: &mut [i16]) {
    for n in 0..N_SAMPLES {
        let mut acc = 0i64;
        let taps = if n + 1 < N_TAPS { n + 1 } else { N_TAPS };
        for k in 0..taps {
            acc += i64::from(i32::from(h[k]) * i32::from(x[n - k]));
        }
        y[n] = (acc >> 15).clamp(i64::from(i16::MIN), i64::from(i16::MAX)) as i16;
    }
}

#[inline(never)]
fn fir_iter(h: &[i16], x: &[i16], y: &mut [i16]) {
    for (n, out) in y.iter_mut().enumerate() {
        let acc = h
            .iter()
            .zip(x[..=n].iter().rev())
            .fold(0i64, |acc, (&a, &b)| acc + i64::from(i32::from(a) * i32::from(b)));
        *out = (acc >> 15).clamp(i64::from(i16::MIN), i64::from(i16::MAX)) as i16;
    }
}

#[inline(never)]
fn fft_indexed(d: &mut [f32], tw: &[f32]) {
    let mut j = 0usize;
    for i in 1..N_FFT {
        let mut bit = N_FFT >> 1;
        while j & bit != 0 {
            j ^= bit;
            bit >>= 1;
        }
        j ^= bit;
        if i < j {
            d.swap(2 * i, 2 * j);
            d.swap(2 * i + 1, 2 * j + 1);
        }
    }
    let mut len = 2;
    while len <= N_FFT {
        let half = len / 2;
        let step = N_FFT / len;
        let mut i = 0;
        while i < N_FFT {
            for k in 0..half {
                let (wr, wi) = (tw[2 * k * step], tw[2 * k * step + 1]);
                let (p, q) = (2 * (i + k), 2 * (i + k + half));
                let tr = d[q] * wr - d[q + 1] * wi;
                let ti = d[q] * wi + d[q + 1] * wr;
                d[q] = d[p] - tr;
                d[q + 1] = d[p + 1] - ti;
                d[p] += tr;
                d[p + 1] += ti;
            }
            i += len;
        }
        len <<= 1;
    }
}

struct Data {
    a: [i8; N_MAT * N_MAT],
    b: [i8; N_MAT * N_MAT],
    c: [i32; N_MAT * N_MAT],
    h: [i16; N_TAPS],
    x: [i16; N_SAMPLES],
    y: [i16; N_SAMPLES],
    fft_in: [f32; 2 * N_FFT],
    fft: [f32; 2 * N_FFT],
    tw: [f32; N_FFT],
}

static DATA: static_cell::ConstStaticCell<Data> = static_cell::ConstStaticCell::new(Data {
    a: [0; N_MAT * N_MAT],
    b: [0; N_MAT * N_MAT],
    c: [0; N_MAT * N_MAT],
    h: [0; N_TAPS],
    x: [0; N_SAMPLES],
    y: [0; N_SAMPLES],
    fft_in: [0.0; 2 * N_FFT],
    fft: [0.0; 2 * N_FFT],
    tw: [0.0; N_FFT],
});

struct Out<'d>(UartTx<'d, Blocking>);

impl Write for Out<'_> {
    fn write_str(&mut self, s: &str) -> core::fmt::Result {
        self.0.blocking_write(s.as_bytes()).map_err(|_| core::fmt::Error)
    }
}

fn load_i16(dst: &mut [i16], src: &[u8]) {
    for (d, s) in dst.iter_mut().zip(src.chunks_exact(2)) {
        *d = i16::from_le_bytes([s[0], s[1]]);
    }
}

fn load_f32(dst: &mut [f32], src: &[u8]) {
    for (d, s) in dst.iter_mut().zip(src.chunks_exact(4)) {
        *d = f32::from_le_bytes([s[0], s[1], s[2], s[3]]);
    }
}

fn dump(o: &mut Out, name: &str, n: usize, word: impl Fn(usize) -> u32) {
    for i in (0..n).step_by(8) {
        let _ = write!(o, "OUT,{name},{i}");
        for k in i..n.min(i + 8) {
            let _ = write!(o, ",{:08x}", word(k));
        }
        let _ = write!(o, "\r\n");
    }
}

fn time(o: &mut Out, name: &str, d: &mut Data, prep: fn(&mut Data), run: impl Fn(&mut Data)) {
    let mut cycles = [0u32; RUNS];
    for i in 0..RUNS + WARMUP {
        prep(d);
        cortex_m::asm::dsb();
        cortex_m::asm::isb();
        let t0 = cortex_m::peripheral::DWT::cycle_count();
        run(black_box(&mut *d));
        black_box(&mut *d);
        cortex_m::asm::dsb();
        let dt = cortex_m::peripheral::DWT::cycle_count().wrapping_sub(t0);
        if i >= WARMUP {
            cycles[i - WARMUP] = dt;
        }
    }
    cycles.sort_unstable();
    let _ = write!(
        o,
        "CSV,{name},{},{},{},{RUNS},{}\r\n",
        cycles[0],
        cycles[RUNS / 2],
        cycles[RUNS - 1],
        env!("GIT_HASH")
    );
}

#[cortex_m_rt::entry]
fn main() -> ! {
    let mut core = cortex_m::Peripherals::take().unwrap();
    core.SCB.enable_icache();
    core.SCB.enable_dcache(&mut core.CPUID);
    embassy_stm32::pac::FLASH.acr().modify(|w| {
        w.set_arten(true);
        w.set_prften(true);
    });
    let mut config = embassy_stm32::Config::default();
    {
        use embassy_stm32::rcc::*;
        config.rcc.hse = Some(Hse { freq: Hertz(8_000_000), mode: HseMode::Bypass });
        config.rcc.pll_src = PllSource::HSE;
        config.rcc.pll = Some(Pll {
            prediv: PllPreDiv::DIV4,
            mul: PllMul::MUL216,
            divp: Some(PllPDiv::DIV2),
            divq: Some(PllQDiv::DIV9),
            divr: None,
        });
        config.rcc.sys = Sysclk::PLL1_P;
        config.rcc.apb1_pre = APBPrescaler::DIV4;
        config.rcc.apb2_pre = APBPrescaler::DIV2;
    }
    let p = embassy_stm32::init(config);
    let sysclk = embassy_stm32::rcc::clocks(&p.RCC).sys.to_hertz().map_or(0, |h| h.0);
    core.DCB.enable_trace();
    cortex_m::peripheral::DWT::unlock();
    core.DWT.enable_cycle_counter();

    let mut uart = usart::Config::default();
    uart.baudrate = 921_600;
    let mut o = Out(UartTx::new_blocking(p.USART3, p.PD8, uart).unwrap());
    let _ = write!(o, "\r\n=== BOOT kernels_rust ===\r\nsysclk_hz={sysclk}\r\n");

    let d = DATA.take();
    for (dst, &s) in d.a.iter_mut().zip(vector!("mat_a")) {
        *dst = s as i8;
    }
    for (dst, &s) in d.b.iter_mut().zip(vector!("mat_b")) {
        *dst = s as i8;
    }
    load_i16(&mut d.h, vector!("fir_h"));
    load_i16(&mut d.x, vector!("fir_x"));
    load_f32(&mut d.fft_in, vector!("fft_x"));
    load_f32(&mut d.tw, vector!("fft_tw"));

    let matmul_i = |d: &mut Data| matmul_indexed(&d.a, &d.b, &mut d.c);
    let matmul_t = |d: &mut Data| matmul_iter(&d.a, &d.b, &mut d.c);
    let fir_i = |d: &mut Data| fir_indexed(&d.h, &d.x, &mut d.y);
    let fir_t = |d: &mut Data| fir_iter(&d.h, &d.x, &mut d.y);
    let fft_prep: fn(&mut Data) = |d| d.fft = d.fft_in;
    let fft_run = |d: &mut Data| fft_indexed(&mut d.fft, &d.tw);
    let nothing: fn(&mut Data) = |_| {};

    matmul_i(d);
    dump(&mut o, "matmul", N_MAT * N_MAT, |i| d.c[i] as u32);
    d.c.fill(0);
    matmul_t(d);
    dump(&mut o, "matmul_iter", N_MAT * N_MAT, |i| d.c[i] as u32);
    fir_i(d);
    dump(&mut o, "fir", N_SAMPLES, |i| i32::from(d.y[i]) as u32);
    d.y.fill(0);
    fir_t(d);
    dump(&mut o, "fir_iter", N_SAMPLES, |i| i32::from(d.y[i]) as u32);
    fft_prep(d);
    fft_run(d);
    dump(&mut o, "fft", 2 * N_FFT, |i| d.fft[i].to_bits());

    time(&mut o, "matmul", d, nothing, matmul_i);
    time(&mut o, "matmul_iter", d, nothing, matmul_t);
    time(&mut o, "fir", d, nothing, fir_i);
    time(&mut o, "fir_iter", d, nothing, fir_t);
    time(&mut o, "fft", d, fft_prep, fft_run);
    let _ = write!(o, "DONE\r\n");
    loop {
        cortex_m::asm::wfi();
    }
}
