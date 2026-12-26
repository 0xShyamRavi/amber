#!/usr/bin/env bash
# Design smoke tests (Icarus Verilog): one testbench per block, plus the whole chip.
# They check that a block basically works before handoff; full verification lives in dv/.
# usage: test/unit/run.sh [name-filter]
set -uo pipefail
cd "$(dirname "$0")/../.."
out=test/unit/build; mkdir -p "$out"
rtl=$(sed -n '/source_files:/,/^pinout:/s|^ *- "\(.*\)"|src/\1|p' info.yaml)
models=$(ls test/models/*.v)
filter=${1:-}; pass=0; fail=0
t() {  # testbench [PARAM=value ...]
  local tb=$1; shift
  [[ $tb == *"$filter"* ]] || return 0
  local ps=(); for p in "$@"; do ps+=(-P "$tb.$p"); done
  local n; n=$(echo "$tb $*" | tr -c 'A-Za-z0-9_\n' '_')
  if iverilog -g2012 -DFUNCTIONAL -s "$tb" -o "$out/$n" "${ps[@]}" "test/unit/$tb.v" $rtl $models > "$out/$n.log" 2>&1 &&
     vvp -n "$out/$n" >> "$out/$n.log" 2>&1 && grep -q '^PASS' "$out/$n.log" && ! grep -q '^FAIL' "$out/$n.log"; then
    echo "pass  $tb $*"; pass=$((pass + 1))
  else
    echo "FAIL  $tb $*"; tail -8 "$out/$n.log"; fail=$((fail + 1))
  fi
}
for l in 1 2; do t tb_operators LATCH=$l; done
t tb_operators_oreg
for l in 1 2; do t tb_op_timer LATCH=$l; done
for l in 1 2; do t tb_op_serdes LATCH=$l; done
t tb_xbar M=53 N=58 C=1 LATCH=2 OREG=0
t tb_xbar M=24 N=20 C=2 LATCH=2 OREG=1
t tb_xbar C=2 CTXREG=1 LATCH=2 CTXMODE=1
t tb_fifo_pool NF=12 MODE=0 TXN=1 PART=1 K=6 SKID=1 "TXNM=12'h00f"
t tb_fifo_pool NF=8 MODE=0 TXN=1
t tb_push_hold
t tb_host_spi NP=8 SCK_NS=66.7
t tb_host_spi NP=8 SCK_NS=1000.0
t tb_gpio
t tb_pair_codec
t tb_cfg_bus
t tb_amber_cfg
t tb_amber_ctrl
t tb_tia_fabric
t tb_tia_act SLOTS=4 W=8
t tb_tia_events NEV=16 MODE=1 OVF=1
t tb_tia_events NEV=64 MODE=1 OVF=1
t tb_tia_events NEV=64 MODE=2
t tb_tia_engine LAYOUT=48 SLOTS=4 WIN=4 K=1 GTM=16 G=80 CFGL=2 ICG=1
t tb_tia_engine LAYOUT=48 SLOTS=4 WIN=6 K=1 GTM=16 G=80
t tb_tia_top WIN=4 CFGL=2 "NPSV=32'h08081010" ICG=1
t tb_amber
echo "$pass passed, $fail failed"
[ $fail = 0 ]
