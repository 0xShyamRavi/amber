# Build flow

Tiny Tapeout's flow builds the chip: `info.yaml` lists the sources and `src/config.json` holds the
LibreLane settings. The files that `config.json` uses are in `src/pnr/`:

| file | purpose |
|---|---|
| `amber.sdc` | timing constraints: 60 MHz, setup / hold uncertainty 0.25 / 0.10 ns, config latches as false paths |
| `pdn_cfg.tcl`, `odb_stripes.py` | power grid, with the stripes extended over the SRAM macros |
| `cts_noid.tcl` | clock tree synthesis without macro insertion delay |
| `lib_fo16/` | the PDK cell timing libraries with one change: `default_max_fanout` 16 instead of 8 |

The two `librelane_plugin_*.py` files stay in the repo root: LibreLane loads plugins from the
directory it runs in.

## Commands

```bash
source .venv/bin/activate                 # Python 3.11, tt/requirements.txt and librelane
test/unit/run.sh                          # block smoke tests
(cd test && make clean && make)            # pin-level cocotb tests
./tt/tt_tool.py --create-user-config --pdk ihp-sg13cmos5l
./tt/tt_tool.py --harden --pdk ihp-sg13cmos5l        # full build into runs/wokwi/ (hours)
```

`tt/` is a clone of TinyTapeout/tt-support-tools.

## Analysis scripts

| script | reports |
|---|---|
| `bufclass.py <liberty> <netlist>` | cell area by purpose: logic, clock, hold, fanout, ... |
| `guide_map.py <after_grt.guide> <layer> <xmax_um> [tile_um]` | routing demand map |
| `drc_regions.py <run_dir>` | detailed-routing violations by floorplan region |
