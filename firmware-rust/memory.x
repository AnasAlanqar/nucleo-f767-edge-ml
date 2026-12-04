/* Same placement as the C linker script: code in flash (AXI), data and stack in DTCM. */
MEMORY
{
  FLASH : ORIGIN = 0x08000000, LENGTH = 2048K
  RAM   : ORIGIN = 0x20000000, LENGTH = 128K
}
