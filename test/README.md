# Tests

- `test.py`: cocotb tests through the chip pins. `make` runs them on the RTL. `make GATES=yes` runs them
  on a gate-level netlist copied to `gate_level_netlist.v` (needs `PDK_ROOT`). CI runs both.
- `unit/run.sh`: Icarus smoke tests, one testbench per block and one for the whole chip.
- `models/`: simulation models of the SRAM macro (from the IHP PDK) and the clock-gating cell.
