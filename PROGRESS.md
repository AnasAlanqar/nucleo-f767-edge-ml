# Progress

## Phase 0: recon (done)
Board: NUCLEO-F767ZI, ST-LINK/V2.1, chip 0x451, VCP /dev/ttyACM0. Pre-project
flash backed up outside the repo (~/nucleo-f767-flash-backup/).
No Ethernet cable yet: ask again before the phase 5 dashboard.

## Phase 1: C bring-up (done, gate passed)
Passed on hardware (results/phase1_selftest.txt):
- 216 MHz, over-drive, 7 WS, I/D-cache on, VCP at 921600
- DWT vs SysTick, LSE cross-check, LED pin readback, RNG, die temperature, CRC
- Laptop clock check: -56 ppm (results/clock_check.csv, git=nogit build)
- Button toggles LD2 (results/phase1_button.txt)

Open:
- LED light output not visually confirmed (pin readback and button toggle are logged).
- First boot with a freshly started LSE read +0.127 %; later runs +0.003 %.
  Suspected LSE settling (2 s delay added); not reproduced or proven.
- A clock check by reading uwTick over SWD read -0.79 % and was discarded;
  probable debugger disturbance, not proven.
- Linker warns about an RWX LOAD segment (harmless, not yet silenced).

Next: phase 2 (TFLite Micro, benchmarks).
