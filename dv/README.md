# Design verification

Owned by the DV agent. Planned contents: the verification plan, block and top-level tests, reference
models, formal checks, coverage and results.

- Tests check a fixed commit against the architecture spec, not against the RTL.
- DV reports bugs and does not edit `src/`. Design does not edit `dv/`.
- Existing starting points: `test/unit/` (design smoke tests, one per block, `test/unit/run.sh`) and
  `test/` (cocotb tests through the chip pins, run by CI on the RTL and the gate-level netlist).
