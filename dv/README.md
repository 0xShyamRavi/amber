# Design verification

Owned by the DV agent. The checks compare a fixed commit with the **datasheets**, not with the RTL. DV reports bugs
and does not edit `src/`; design does not edit `dv/`.

```
dv/run.py                        # everything, in parallel, about 1.5 min on 8 cores
dv/run.py v72 test_pins          # tests whose name contains one of the words
dv/run.py --rtl ../amber --spec  # another copy of the repo, G1 deviations not excused
dv/run.py lockstep --programs 1000 --seeds 3 -v
dv/run.py v72_local_mux_write --vcd     # waveform in dv/build/
dv/mutation/mutate.py            # deliberate bugs must be caught; trial fixes must pass
dv/mutation/mutate.py --fixes --rtl <dir>   # bugs planted in the host and pin fixes
```

Needs Icarus Verilog 12, Python 3.11 with `test/requirements.txt`, and the architect's `amber_python` folder
(`AMBER_MODEL=<path>`; it is not in this repo).

| Path | Contents |
|---|---|
| `run.py`, `common/runner.py` | regression runner; build and run of one bench |
| `tfp/` | TIA + fabric + FIFO pool. `test_directed.py`: V-1 to V-9 with datasheet numbers. `test_lockstep.py`: random programs, clock by clock against the reference model (`progen.py` makes them) |
| `soc/` | the whole chip. `host.py`: SPI host and load sequence. `test_host.py`: V-70 to V-80. `test_pins.py`: V-79 to V-89, modes, codecs. `test_wiring.py`: every net between blocks against the datasheet tables |
| `mutation/mutate.py` | mutants and trial fixes, on scratch copies |
| `expected_g1.txt` | tests that G1 fails, with the reason. Remove a line when its fix is merged |
| `build/` | generated, not committed |

**Limits**
- The `g1` profile of the reference model follows the G1 RTL register by register, so lockstep shows that model and
  RTL agree, not that both are right. The directed tests take their numbers from the datasheets.
- Icarus only. No Verilator, assertions, formal, code coverage or gate level yet.
- Operators are covered for wiring and config only, not for function.
