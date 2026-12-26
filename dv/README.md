# Design verification

Owned by the DV agent. The checks compare a fixed commit with the **datasheets**, not with the RTL. DV reports bugs
and does not edit `src/`; design does not edit `dv/`.

```
dv/run.py                        # everything, in parallel, about 1.5 min on 8 cores
dv/run.py v72 test_pins          # tests whose name contains one of the words
dv/run.py --rtl ../amber --spec  # another copy of the repo, known failures not excused
dv/run.py lockstep --programs 1000 --seeds 3 -v
dv/run.py v72_local_mux_write --vcd     # waveform in dv/build/
dv/mutation/mutate.py            # deliberate bugs must be caught; trial fixes, if any, must pass
```

Needs Icarus Verilog 12, Python 3.11 with `test/requirements.txt`, and the architect's `amber_python` folder
(`AMBER_MODEL=<path>`; it is not in this repo).

| Path | Contents |
|---|---|
| `run.py`, `common/runner.py` | regression runner; build and run of one bench |
| `tfp/` | TIA + fabric + FIFO pool. `test_directed.py`: V-1 to V-9 with datasheet numbers. `test_lockstep.py`: random programs, clock by clock against the reference model (`progen.py` makes them) |
| `ops/` | operators at unit level: `test_timer.py` (V-50, V-104) and `test_serdes.py` (V-51 to V-54, V-100), run only on RTL with the new operators (`--rtl`). `checks_small.py`: checks for run counter, glue cells, linear unit, table FSM and matcher (V-55 to V-59); `on_model.py` runs all of them on the architect's model, with planted bugs; `test_small.py` runs those for the table FSM and the matcher on the RTL, the others wait for their RTL |
| `formal/` | proofs with the SAT solver inside Yosys, no other tool needed: `prove.py` proves the arbiter bound (V-38) and the FIFO pointer rules of the pool and the push hand-shake of the fabric (V-32, V-39) for runs of any length, then checks that a tighter bound and 15 planted bugs are not provable. The assumptions about the engine are watched in simulation by `tfp_top.v`. Run it on its own; `run.py` does not start it |
| `tfp/test_push.py`, `soc/test_push_chip.py` | push hand-shake and transaction enable, V-21, V-30 to V-44, V-101 to V-103; runs only on RTL that has them |
| `tfp/test_actions.py` | new TIA actions and head-arrival events, V-10 to V-13 and V-20 to V-24; runs only on RTL that has them |
| `soc/` | the whole chip. `host.py`: SPI host and load sequence. `test_host.py`: V-70 to V-80. `test_pins.py`: V-79 to V-89, modes, codecs. `test_wiring.py`: every net between blocks against the datasheet tables. `test_spi.py`: the SPI controller program end to end, with a target written from the Motorola guide; needs the model's `programs/`. `test_i2c.py`: the same for the I2C controller, bus and target from NXP UM10204 |
| `mutation/mutate.py` | mutants and trial fixes, on scratch copies |
| `ci_tests.txt` | the tests that need no reference model. `run.py --ci` runs exactly these; `.github/workflows/dv.yaml` does it on every push, with the proofs of `formal/` |
| `common/no_model/` | stands in for the reference model where `AMBER_MODEL` is not set: a test that uses the model fails, it never passes without it |
| `soc/test_gates.py`, `run.py --gates` | the gate-level netlist beside the RTL on the same pins, every output compared in every clock |
| `soc/test_waves.py` | pin-only VCD files of single transfers for sigrok, in `build/waves` |
| `known_failures.txt` | tests that fail because an approved change is not built yet. Remove a line when its fix is merged |
| `build/` | generated, not committed |

**Branches:** `dv/g1-bench` checks G1 (2c21840). `dv/post-g1-bench` follows design's branches after G1; its `src/` is design's, merged unchanged.

**Limits**
- The `g1` profile of the reference model follows the G1 RTL register by register, so lockstep shows that model and
  RTL agree, not that both are right. The directed tests take their numbers from the datasheets.
- Icarus only. No Verilator, assertions, formal, code coverage or gate level yet.
- Run counter, glue cells and linear unit are covered in the RTL for wiring and config only, not for function.
