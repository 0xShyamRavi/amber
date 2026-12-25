## How it works

Amber is a programmable protocol emulator. Protocols are loaded over SPI after fabrication: nothing
about a specific protocol is fixed in the hardware.

- **Triggered-instruction engine (TIA):** four concurrent slots. Each evaluates a window of rules every
  clock and fires the first rule whose condition holds. Rules live in a 256 x 48 SRAM.
- **Stream operators:** six timers, four 32-bit SerDes, four run-length counters, glue logic, a table
  state machine, three linear units (CRC / LFSR) and three 32-bit pattern matchers.
- **Crossbar:** 53 inputs to 58 outputs, connecting pins and operators.
- **FIFO pool:** twelve FIFOs sharing a second 256 x 48 SRAM, between the operators, the TIA and the host.
- **Pin layer:** input synchronisers, glitch filters, open-drain and dynamic output enables, and two
  differential-pair codecs on `uio[3:0]`.

The host reaches every configuration word through a 12-bit register map over SPI (mode 0, up to
15 MHz with the 60 MHz clock).

## How to test

Connect an SPI host to `ui[0]` (SCK), `ui[1]` (CS_N), `ui[2]` (MOSI) and `uo[7]` (MISO), run the chip
at 60 MHz and release reset. A first check without any program:

1. Write 0x4 to register 0x910 to halt the engine, then read 0x920: bit 17 is set once it has halted.
2. Write 0 to 0x907 and to 0x900-0x905 (plain pins).
3. Write 0 to 0x800, which connects `ui[3]` to `uo[0]`. The output now follows the input.

The frame format is described at the top of `src/host_spi/host_spi.v`, and the register map in
`src/config/amber_cfg.v`.

## External hardware

An SPI host, such as the RP2350 on the Tiny Tapeout demo board. Protocols may need their own external
parts, for example pull-ups for I2C.
