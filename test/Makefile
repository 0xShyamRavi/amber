# Makefile
# See https://docs.cocotb.org/en/stable/quickstart.html for more info

# defaults
SIM ?= icarus
FST ?= -fst # Use more efficient FST format
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = tt_um_0xshyamravi_amber.v \
  common/tia_store.v \
  common/tia_prio.v \
  common/tia_onehot_mux.v \
  operators/op_cfg.v \
  operators/op_timer.v \
  operators/op_presc.v \
  operators/op_serdes.v \
  operators/op_run.v \
  operators/op_glue.v \
  operators/op_tfsm.v \
  operators/op_tfsm_ix.v \
  operators/op_lin.v \
  operators/op_pm.v \
  operators/op_lmux.v \
  xbar/xbar.v \
  fifo_pool/fifo_pool.v \
  fifo_pool/push_hold.v \
  host_spi/host_spi.v \
  fabric/tia_fabric.v \
  pins/amber_pins.v \
  pins/gpio_bank.v \
  pins/gpio_pin.v \
  pins/pair_codec.v \
  pins/pair_codecs.v \
  pins/pin_setclr.v \
  config/amber_cfg.v \
  config/cfg_bus.v \
  control/amber_ctrl.v \
  tia/tia_top.v \
  tia/tia_engine.v \
  tia/tia_rule_mem.v \
  tia/tia_regcmp.v \
  tia/tia_act.v \
  tia/tia_rf.v \
  tia/tia_alu.v \
  tia/tia_adec.v \
  tia/tia_events.v

ifneq ($(GATES),yes)

# RTL simulation:
SIM_BUILD				= sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
COMPILE_ARGS    += -DFUNCTIONAL
# The clock-gating cell (at gate level it comes from the PDK cell models)
VERILOG_SOURCES += $(PWD)/models/sg13cmos5l_lgcp_1.v

else

# Gate level simulation:
SIM_BUILD				= sim_build/gl
COMPILE_ARGS    += -DGL_TEST
COMPILE_ARGS    += -DFUNCTIONAL
COMPILE_ARGS    += -DSIM
# Cell models for the PDK in $(PDK) (ihp-sg13cmos5l or ihp-sg13g2), e.g. sg13cmos5l_stdcell.v
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
PDK_LIBS_REF = $(PDK_ROOT)/$(PDK)/libs.ref
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_io/verilog/$(PDK_CELL_PREFIX)_io.v
# Newer PDK versions ship the UDP (user-defined primitive) models in a separate file
VERILOG_SOURCES += $(wildcard $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_udp.v)
VERILOG_SOURCES += $(PDK_LIBS_REF)/$(PDK_CELL_PREFIX)_stdcell/verilog/$(PDK_CELL_PREFIX)_stdcell.v

# this gets copied in by the GDS action workflow
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v

endif

# SRAM macro simulation models (from the IHP PDK), for RTL and gate level
VERILOG_SOURCES += $(PWD)/models/RM_IHPSG13_1P_256x48_c2_bm_bist.v
VERILOG_SOURCES += $(PWD)/models/RM_IHPSG13_1P_core_behavioral_bm_bist.v

# Allow sharing configuration between design and testbench via `include`:
COMPILE_ARGS 		+= -I$(SRC_DIR)

# Include the testbench sources:
VERILOG_SOURCES += $(PWD)/tb.v
TOPLEVEL = tb

# List test modules to run, separated by commas and without the .py suffix:
COCOTB_TEST_MODULES = test

# include cocotb's make rules to take care of the simulator setup
include $(shell cocotb-config --makefiles)/Makefile.sim
