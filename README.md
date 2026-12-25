![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# Amber: a programmable protocol emulator

Amber is a Tiny Tapeout chip (IHP SG13CMOS5L, 8x4 tiles, 60 MHz) for the Jane Street protocol
emulator competition. Protocols are loaded over SPI after fabrication and run on a
triggered-instruction engine, a set of stream operators and a programmable crossbar.

Start with [docs/info.md](docs/info.md) for how it works and how to test it.

## Repository

| path | contents |
|---|---|
| `src/` | RTL, one folder per block, plus the Tiny Tapeout build settings (`config.json`, `pnr/`) |
| `test/` | pin-level cocotb tests (RTL and gate level) and block smoke tests (`test/unit/`) |
| `dv/` | design verification |
| `sw/` | assembler and example protocol programs |
| `flow/` | how to build, and layout analysis scripts |
| `docs/` | documentation |

### RTL (`src/`)

| folder | block |
|---|---|
| `tt_um_0xshyamravi_amber.v` | top level: connects everything to the pins |
| `tia/` | triggered-instruction engine: rules, events, register file, actions |
| `operators/` | timers, SerDes, run counters, glue logic, table FSM, linear units, matchers |
| `xbar/` | crossbar between pins and operators |
| `fabric/` | connects the TIA to the operators, FIFOs and pins |
| `fifo_pool/` | twelve FIFOs in one SRAM |
| `host_spi/` | host SPI interface |
| `config/` | register map and configuration bus |
| `control/` | reset, run / halt, status and interrupts |
| `pins/` | pin cells, differential-pair codecs, pin set / clear |
| `common/` | small modules shared by several blocks |
| `macros/` | port-only model of the SRAM macro |

## License

Apache 2.0, see [LICENSE](LICENSE). The SRAM power-stripe step in `src/pnr/` and
`librelane_plugin_sram_pdn.py` is based on Ken Pettit's work (credited in the files), and the SRAM
models and cell libraries come from the IHP Open PDK; all are Apache 2.0.
