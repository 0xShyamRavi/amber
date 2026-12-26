#!/usr/bin/env python3
"""Can the checks fail, and can they pass? Runs tests on edited scratch copies of src/.

  dv/mutation/mutate.py [name-filter ...] [--rtl DIR] [--jobs J]

MUTANTS: one deliberate bug each; at least one of the listed tests must fail.
NEXT:    a trial version of an approved change that is not built yet; the listed tests must pass.
The copies live in dv/build/mut_*; src/ is never touched. Trial fixes are evidence, not proposals.
"""
import argparse, os, shutil, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common"))
import runner

T, S = ("tfp_top", ["tfp/tfp_top.v"]), ("soc_top", ["soc/soc_top.v"])
LS = (T, "test_lockstep", "lockstep")
D = lambda n: (T, "test_directed", n)
H = lambda n: (S, "test_host", n)
P = lambda n: (S, "test_pins", n)
W = lambda n: (S, "test_wiring", n)
E, V, F, B = "tia/tia_engine.v", "tia/tia_events.v", "fifo_pool/fifo_pool.v", "fabric/tia_fabric.v"
TOP, SPI, CT = "tt_um_0xshyamravi_amber.v", "host_spi/host_spi.v", "control/amber_ctrl.v"

# bugs in the logic that rtl/host-pin-fixes added
FIX_MUTANTS = [
    ("fx_en_oe", "pins/gpio_pin.v", "oe <= en & (", "oe <= (", [P("v83_pins_enable"), P("v79_pads_after_reset")]),
    ("fx_en_out", "pins/gpio_pin.v", "q  <= en & (mode != 3) & v;", "q  <= (mode != 3) & v;", [P("v83_pins_enable")]),
    ("fx_inv", "pins/gpio_bank.v", ".o_inv(inv[k])", ".o_inv(inv[0])", [P("v89_invert")]),
    ("fx_filter", "pins/gpio_pin.v", "cnt == cfg[1:0])", "cnt >= 2'd1)", [P("v81_filter")]),
    ("fx_guard_rules", CT, "ok[R_TIA] = quiesced & ctrl[2];", "ok[R_TIA] = quiesced;", [H("v77_guard")]),
    ("fx_guard_strobe", CT, "cfg_addr[4:2] == 3'b100", "cfg_addr[4]", [H("v87_strobes_while_running")]),
    ("fx_guard_err", CT, "if (|blocked) err", "if (|blocked[9:0]) err", [H("v87_strobes_while_running")]),
    ("fx_srst_run", CT, "ctrl_wdata[0] & ~ctrl_wdata[1]}", "ctrl_wdata[0]}", [H("v86_soft_reset_keeps_bits"), H("v77_soft_reset")]),
    ("fx_ctrl_reset", CT, "ctrl <= 10'h100;", "ctrl <= 10'h300;", [H("v77_reset_value"), P("v79_pads_after_reset")]),
    ("fx_pop_x", SPI, "wire         p_ok = x < NP && ", "wire         p_ok = ", [H("v75_pop_invalid_port")]),
    ("fx_pop_nochk", SPI, "if (pvalid) pop", "if (1'b1) pop", [H("v82_pop_arrival_during_read")]),
    ("fx_push_x", SPI, "else if (x < NPU) begin", "else if (x < NP) begin", [H("v76_push_invalid_port")]),
    ("fx_push_flag", SPI, "end else if (x < NP) ovf[x[PW-1:0]] <= 1'b1;", "end else ovf[x[PW-1:0]] <= 1'b1;", [H("v84_push_invalid_while_held")]),
    ("fx_irq_active", SPI, "if (!active) miso <=", "if (1'b1) miso <=", [H("v85_miso_interrupt")]),
    ("fx_irq_mask", SPI, "if (!active) miso <= |(pend & mask);", "if (!active) miso <= |pend;", [H("v85_miso_interrupt")]),
    ("fx_host_ready", TOP, "q_pr[7:4] & ~f_push[7:4]", "q_pr[7:4]", [H("v91_host_entries")]),
]
MUTANTS = [
    ("eng_early_fire", E, "assign g[w] = (&ld[w:0])", "assign g[w] = ld[w]", [LS]),
    ("eng_no_abort", E, "wire abort_r      = rleft != 0 && sc[rslot];", "wire abort_r      = 1'b0;", [LS, D("v4d_abort_and_chain")]),
    ("eng_prio_ignored", E, "if (pend[a] && prio[a*2 +: 2] > pmax)", "if (1'b0)", [LS, D("v4a_priority_order")]),
    ("eng_rr_stuck", E, "rr <= (gslot + 1) % SLOTS;", "rr <= 0;", [LS, D("v4b_round_robin")]),
    ("eng_ack_early", E, "&& !(rd_v && rd_slot == sa)", "&& !(1'b0 && rd_slot == sa)", [LS, D("v8_halt")]),
    ("eng_consume_late", "tia/tia_top.v", ".consume(consume_c[63:0])", ".consume(consume[63:0])", [LS, D("v1_event_to_fire"), D("v5_event_with_consume")]),
    ("ev_consume_beats_new", V, "else        ev_q <= in | (ev_q & ~(consume | evclr) & lm);", "else        ev_q <= (in | (ev_q & lm)) & ~((consume | evclr) & lm);", [LS, D("v5_event_with_consume")]),
    ("ev_ovf_on_consume", V, "|(in & ev_q & lm & ~consume & ~evclr)", "|(in & ev_q & lm & ~evclr)", [LS, D("v5_event_with_consume")]),
    ("ev_ovf_never", V, "|(in & ev_q & lm & ~consume & ~evclr)", "1'b0", [D("v6_overflow")]),
    ("alu_shr_wide", "tia/tia_alu.v", "4'd8: y = a >> b[SH-1:0];", "4'd8: y = a >> b;", [LS]),
    ("cmp_ge_gt", "tia/tia_regcmp.v", "default: r = (a >= b);", "default: r = (a > b);", [D("compare_unit")]),
    ("fab_upper_slot_wins", B, "for (s = SLOTS - 1; s >= 0; s = s - 1) begin", "for (s = 0; s < SLOTS; s = s + 1) begin", [D("push_same_fifo")]),
    ("pool_full_late", F, "assign full[f]  = used == size;", "assign full[f]  = used == size + 1;", [D("v9a_pool_random"), D("v9b_pop_rate_and_capacity")]),
    ("pool_commit_beats_drop", F, "wire       want = T && (wcommit[f] || cwait) && !wdrop[f];", "wire       want = T && (wcommit[f] || cwait);", [D("v9c_txn_controls")]),
    ("pool_rewind_prefetch", F, "({1'b0, cnt} + infl) < SKID && !flush;", "({1'b0, cnt} + infl) < SKID;", [LS, D("v9a_pool_random"), D("v9c_txn_controls")]),
    ("pool_rewind_keeps_head", F, "if (flush) cnt <= 0;", "if (1'b0) cnt <= 0;", [D("v9c_txn_controls"), D("v9a_pool_random")]),
    ("pool_release_none", F, "else if (rrelease[f] && !flush) rcr <= rp;", "", [D("v9b_pop_rate_and_capacity")]),
    ("spi_len_ignored", SPI, "lm1 <= rx[2:0]; wb <= 0;", "lm1 <= rx[2:0] | 1; wb <= 0;", [H("v70_write_lengths")]),
    ("spi_no_restart", SPI, "if (start) begin bcnt <= 0;", "if (start) begin", [H("v71_abort")]),
    ("spi_ovf_clears_never", SPI, "(irq_src & ~src_q); ovf <= 0; end", "(irq_src & ~src_q); end", [H("v74_push")]),
    ("spi_pend_no_edge", SPI, "pend  <= pend | (irq_src & ~src_q);", "pend  <= pend | irq_src;", [H("v78_interrupts")]),
    ("cfg_region_wide", "config/amber_cfg.v", "4'd0, 4'd0, 4'd0, 4'd3, 4'd5", "4'd4, 4'd0, 4'd0, 4'd3, 4'd5", [H("v72_map_mapped_first")]),
    ("ctl_quiesced_any", CT, "((halt_ack & hreq) == hreq)", "1'b1", [H("v77_quiesced")]),
    ("ctl_slot_halt_all", CT, "| ctrl[7:4];", "| {4{|ctrl[7:4]}};", [H("v77_halt")]),
    ("top_lmux_swap", TOP, "sp[k], f_so[k], act};\n      assign li_src[(5*k+1)", "sp[k], act, f_so[k]};\n      assign li_src[(5*k+1)", [W("wiring")]),
    ("top_ev_order", TOP, "t_ev[5], t_ev[4], t_ev[3], t_ev[2], t_ev[1], t_ev[0]};", "t_ev[4], t_ev[5], t_ev[3], t_ev[2], t_ev[1], t_ev[0]};", [W("wiring")]),
    ("top_rdback_shift", TOP, "{21'd0, f_so, f_ev", "{20'd0, f_so, f_ev, 1'b0", [W("wiring")]),
    ("top_word1", TOP, "t_ovf, t_busy, t_ready, t_fire", "t_ovf, t_busy, t_fire, t_ready", [W("wiring_events_status")]),
    ("pin_od_drives", "pins/gpio_pin.v", "q  <= en & (mode != 3) & v;", "q  <= en & v;", [P("output_modes")]),
    ("pin_set_wins", "pins/pin_setclr.v", "sr <= (sr | set) & ~clr;", "sr <= (sr & ~clr) | set;", [P("set_clear")]),
    ("codec_ls_rx", "pins/pair_codec.v", "((j & ~ls) | (k & ls))", "j", [P("codec_usb")]),
]
M1 = (TOP, ".cfg_we(we[4]), .cfg_addr(ca[3:0]),", ".cfg_we(we[4]), .cfg_addr({1'b0, ca[2:0]}),")
M2 = (TOP, ".cfg_we(we[1]), .cfg_addr(ca),", ".cfg_we(we[1] && !ca11[6]), .cfg_addr(ca),")
# bugs in R-ISA and R-HA (RTL with feature TIA2)
A = lambda n: (T, "test_actions", n)
DEC, ACT, TT = "tia/tia_adec.v", "tia/tia_act.v", "tia/tia_top.v"
TIA2_MUTANTS = [
    ("ha_no_kill", TT, ".kill(stale)", ".kill(64'd0)", [A("v23_rewind_fifo_0_1"), A("v23_rewind_halted"), A("v22_waiting_entry")]),
    ("ha_rewind_ignored", TT, "{12{start}} | {8'd0, rewind}", "{12{start}}", [A("v23_rewind_fifo_0_1"), A("v23_rewind_halted")]),
    ("ha_no_report_at_start", B, "(f_land | (~f_empty & {NF{start}}))", "f_land", [A("v22_waiting_entry")]),
    ("ha_level_not_pulse", B, "(f_land | (~f_empty & {NF{start}}))", "~f_empty", [A("v20_one_fire_per_entry")]),
    ("isa_tag_not_kept", ACT, "dst[0] ? h[11:8]", "1'b0 ? h[11:8]", [A("v10_pop_push_move")]),
    ("isa_push_imm_fifo", DEC, "(a_push && use_imm) ? src", "1'b0 ? src", [A("v10_pop_push_move")]),
    ("isa_pin_clear", DEC, "imm[3:0]} + 5'd15", "imm[3:0]} + 5'd16", [A("v10_cmd_pin")]),
    ("isa_side_push_alu", ACT, "(a_pop | a_move) ? hd", "a_move ? hd", [A("v12_pop_with_side_push")]),
    ("isa_txn_swapped", DEC, "16'd1 << {dst[1:0], imm[1:0]}", "16'd1 << {dst[1:0] ^ 2'd1, imm[1:0]}", [A("v13_transactions")]),
    ("isa_heads_0_3", ACT, "hv[hsel*12 +: 12]", "hv[hsel[1:0]*12 +: 12]", [A("v11_four_pops_together")]),
]

NEXT = []            # trial versions of approved changes that are not in design's branches yet: (name, [edits], [tests])

# bugs in R-PUSH, R-TXN, R-FIX-11 to 14, R-OP (RTL with feature PUSH)
Q = lambda n: (T, "test_push", n)
C = lambda n: (S, "test_push_chip", n)
HOLD, TM = "fifo_pool/push_hold.v", "operators/op_timer.v"
PUSH_MUTANTS = [
    ("f11_se1_level", "pins/pair_codec.v", "s1 & ~se1_p", "s1", [P("v94_se1_event")]),
    ("f12_clear_wins", SPI, "(pend & ~rx) | (irq_src & ~src_q); ovf", "(pend | (irq_src & ~src_q)) & ~rx; ovf", [H("v95_interrupt_set_wins")]),
    ("ps_no_hold", B, "wire [NF-1:0]    hold = REG ? f_push & ~push_gone : {NF{1'b0}};", "wire [NF-1:0]    hold = {NF{1'b0}};", [Q("v32_back_to_back"), LS]),
    ("ps_no_stall_own", B, "(t_any[k] || w1 || own)", "(t_any[k] || w1)", [Q("v32_back_to_back"), LS]),
    ("ps_stall_long", B, "own <= REG && (kept[k] || (own && hold16[of]));", "own <= REG && (kept[k] || w1 || (own && hold16[of]));", [Q("v32_back_to_back"), LS]),
    ("ps_stall_all", B, "assign stall[k] = REG && (t_any[k] || w1 || own);", "assign stall[k] = REG && ((|t_any) || w1 || own);", [Q("v32_back_to_back"), LS]),
    ("ps_clash_overwrites", B, "hold[k] ? f_din[k*12 +: 12] : din[k*12 +: 12]", "(hold[k] && !(|t_any)) ? f_din[k*12 +: 12] : din[k*12 +: 12]", [Q("v35_two_slots"), LS]),
    ("ps_clash_no_flag", B, "if (seen[fp] || hold[fp]) lost[fp] = 1'b1;", "if (hold[fp]) lost[fp] = 1'b1;", [Q("v35_two_slots"), LS]),
    ("ps_halt_ack_early", E, "halt_req[sa] && !stall[sa] &&", "halt_req[sa] &&", [Q("v37_halt"), C("v103_chip_halt")]),
    ("ps_commit_no_wait", F, "if (!T || (want && !push[f])) wcr <= wr;", "if (!T || want) wcr <= wr;", [LS]),        # early, but the entry is still included
    ("ps_commit_forgets", F, "cwait <= want && push[f];", "cwait <= 1'b0;", [Q("v34_commit_host_0"), Q("v34_commit_tia_3"), LS]),
    ("ps_drop_keeps_wait", F, "wire       want = T && (wcommit[f] || cwait) && !wdrop[f];", "wire       want = T && ((wcommit[f] && !wdrop[f]) || cwait);", [Q("v34_drop_cancels_commit_0"), LS]),
    ("ps_drop_keeps_held", F, "assign discard[f] = T && wdrop[f];", "assign discard[f] = T && wdrop[f] && !push[f];", [Q("v34_drop_host_0"), Q("v34_drop_tia_3"), LS]),
    ("tx_enable_shared", F, "wire          T = HAS_T && txn_en[f];", "wire          T = HAS_T && |txn_en[3:0];", [Q("v40_txn_enable")]),
    ("tx_off_strobes", F, "assign rewound[f] = flush;", "assign rewound[f] = rrewind[f];", [Q("v40_txn_enable"), LS]),
    ("tx_off_release", F, "if (!T) rcr <= rd; else if (rrelease[f] && !flush) rcr <= rp;", "if (rrelease[f] && !flush) rcr <= rp;", [Q("v41_switch_enable")]),
    ("ch_op_sees_tia", TOP, "assign op_gone = ((q_pr | q_full) & ~f_push) | q_discard;", "assign op_gone = q_pr | q_full | q_discard;", [C("v35_operators_and_tia")]),
    ("ch_flag_full", TOP, "((f_push | op_push) & q_full)", "(f_push & q_full)", [C("v35_operators_and_tia"), C("v36_drop_flags_read_back")]),
    ("ch_flag_clear", TOP, "(ovf_clr ? 12'd0 : q_drop) | q_lost", "q_drop | q_lost", [C("v36_drop_flags_read_back")]),
    ("ch_flag_host", TOP, "((f_push | op_push) & q_full)", "((f_push | op_push | {4'd0, h_push[3:0], 4'd0}) & q_full)", [C("v36_drop_flags_read_back")]),
    ("ch_hold_overwrites", HOLD, "if (in_v && !lost) q <= d;", "if (in_v) q <= d;", [C("v35_operators_and_tia")]),
    ("ch_cap_overwrites", TM, "if (CAP && !cap_lost) capr <= cnt;", "if (CAP) capr <= cnt;", [C("v35_operators_and_tia")]),
    ("ch_matcher_pushes", TOP, "wire [11:0] op_push = {2'b00,", "wire [11:0] op_push = {pm_ev[1:0],", [C("v43_matchers_do_not_push")]),
    ("ch_ring_open", "operators/op_glue.v", "{sout[NC-2:0], sout[NC-1]}", "{sout[NC-2:0], 1'b0}", [C("v44_glue_ring")]),
    ("gate_no_tx", TOP, ".tx_valid(!q_empty[4 + k] && started)", ".tx_valid(!q_empty[4 + k])", [H("v99_start_gate")]),
    ("gate_no_rx", TOP, ".in_v(s_rxv[k] && started)", ".in_v(s_rxv[k])", [H("v99_start_gate")]),
    ("gate_no_capture", TOP, ".cap_en(started)", ".cap_en(1'b1)", [H("v99_start_gate")]),
    ("gate_on_run_bit", TOP, "started <= 1'b0; else if (t_start) started <= 1'b1;", "started <= 1'b0; else started <= u_ctrl.ctrl[0];", [H("v99_start_gate")]),
]


# the new timer (RTL with feature TIMER)
U = lambda n: (("timer_top", ["ops/timer_top.v"]), "test_timer", n)
ULS = U("lockstep_timer")
TIMER_MUTANTS = [("ti_" + n, [(TM, o, w)], [U(t) for t in ts]) for n, o, w, ts in [
    ("saturation", "(step && !(m_cap && sum[16]))", "(step)", ["v50_capture"]),
    ("write_oneshot", "if (restart_cfg) begin run <= 1'b0;", "if (restart_cfg) begin run <= run;", ["v50_write_restarts"]),
    ("write_timeout", "armed <= 1'b0; expired <= 1'b0; end\n", "armed <= armed; expired <= 1'b0; end\n", ["v50_write_restarts"]),
    ("start_gate", "cpush && cap_en) wait_n", "cpush) wait_n", ["v50_capture_push"]),
    ("trail_at_load", "step && !load && cn == T;", "step && cn == T;", ["v50_resync"]),
    ("blank_short", "blank   <= load ? B :", "blank   <= load ? (|B ? B - 8'd1 : B) :", ["v50_resync"]),
    ("gate_pol", "(m_gate && sin[0] != gpol)", "(m_gate && !sin[0])", ["v50_gate"]),
    ("wclk_always", "(m_pulse && wclk && below)", "(m_pulse && wclk)", ["v50_pulse_free"]),
    ("esel_fall", "(esel[1] & ~sin[0] & pe)", "(esel[1] & sin[0] & ~pe)", ["v50_resync", "v50_capture"]),
    ("rate_16", "lead    <= m_rate ? step && sum[16]", "lead    <= m_rate ? step && sum[15]", ["v50_rate"]),
    ("period_eq", "at_p  = cnt >= P;", "at_p  = cnt > P;", ["v50_clock"]),
    ("timeout_repeats", "tk && arm0 && !exp0 :", "tk && arm0 :", ["v50_timeout"]),
    ("hold_level", "if (restart_cfg || hold) begin\n        cnt <= 16'd0; blank <= 8'd0; ge_t <= 1'b0; lead <= 1'b0; trail <= 1'b0; level <= 1'b0;", "if (restart_cfg || hold) begin\n        cnt <= 16'd0; blank <= 8'd0; ge_t <= 1'b0; lead <= 1'b0; trail <= 1'b0;", ["v104_restart_hold"]),
    ("psel_ignored", "= !psel || tick;", "= tick;", ["v50_clock"]),
    ("entries_swapped", "wait_n[1] ? {4'd0, capr[7:0]} : {4'd1, capr[15:8]}", "wait_n[1] ? {4'd1, capr[15:8]} : {4'd0, capr[7:0]}", ["v50_capture_push"]),
    ("held_overwritten", "if (take && (last || !cpush)) capr", "if (take) capr", ["v50_capture_push"]),
]]


SD = "operators/op_serdes.v"
X = lambda n: (("serdes_top", ["ops/serdes_top.v"]), "test_serdes", n)
SERDES_MUTANTS = [("sd_" + n, [(SD, o, w)], [X(t) for t in ts] + [X("lockstep_serdes")]) for n, o, w, ts in [
    ("msb_long", "wire [3:0] idx  = msb ? jmax - j : j;", "wire [3:0] idx  = msb ? (long ? 4'd7 : jmax) - j : j;", ["v51_tx_frames", "v51_rx_frames"]),
    ("tag_last", "{rx_done, 3'd0}", "4'd0", ["v51_rx_frames"]),
    ("parity_odd", "(pmode == 3'd2 && !pacc)", "(pmode == 3'd2 && pacc)", ["v51_tx_framing", "v53_rx_errors_and_tags"]),
    ("parity_mark", "wire        pbit   = pmode == 3'd3 ||", "wire        pbit   = pmode == 3'd4 ||", ["v51_tx_framing"]),
    ("suffix_short", "pc + 4'd1 == nsuf ||", "pc + 4'd1 >= (nsuf > 4'd14 ? 4'd14 : nsuf) ||", ["v51_tx_framing"]),
    ("no_rearm", "|| (!dir && rearm))", ")", ["v52_rx_uart"]),
    ("false_start_event", "st <= IDLE; pc <= 4'd0; end      // false start", "st <= IDLE; pc <= 4'd0; ev1 <= 1'b1; end", ["v52_rx_uart"]),
    ("abort_keeps_count", "ferr <= 1'b0; wcnt <= 8'd0;", "ferr <= 1'b0; if (restart) wcnt <= 8'd0;", ["v54_word_counter"]),
    ("start_keeps_count", "wire [7:0] wc = start_ev ? 8'd0 : wcnt;", "wire [7:0] wc = wcnt;", ["v54_word_counter"]),
    ("count_only_ok_words", "ev0   <= wc == nw;", "ev0   <= wc == nw && !perr_n && !ferr_n;", ["v53_rx_errors_and_tags"]),
    ("overrun_silent", "ev1 <= perr_n || ferr_n || rx_lost;", "ev1 <= perr_n || ferr_n;", ["v53_overrun"]),
    ("underrun_silent", "ev1 <= dead && !aborted;", "ev1 <= 1'b0;", ["v53_underrun_long"]),
    ("empty_start_silent", "if (tx_go && start_ev && !tx_valid && !tx_stale) ev1 <= 1'b1;", "", ["v52_tx_start_modes"]),
    ("idle_waits_tick", "default: if (tick || !tail)", "default: if (tick)", ["v100_idle_level"]),
    ("last_bit_cut", "tail  <= 1'b1;", "tail  <= 1'b0;", ["v100_idle_level", "v51_tx_frames"]),
    ("cts_burst", "wire tx_next = dir && done && start != 2'd3;", "wire tx_next = dir && done;", ["v52_tx_start_modes"]),
    ("em_fall", "(em[1] & ~sin[1] & ptick)", "(em[1] & sin[1] & ~ptick)", ["v51_rx_frames", "v53_protocol_settings"]),
    ("hb_first_half", "wire        samp   = !hb || half;", "wire        samp   = !hb || half || !dir;", ["v51_rx_frames"]),
    ("hb_strobe_early", "if (samp) begin\n              bstb <= 1'b1;", "if (dir ? !half : samp) bstb <= 1'b1;\n            if (samp) begin", ["v51_tx_half_bit_strobe", "v51_tx_frames"]),
    ("burst_gap", "wire tx_next = dir && done && start != 2'd3;", "wire tx_next = 1'b0;", ["v52_back_to_back_pool_timing"]),
    ("rx_before_start", "&& rx_en)", ")", ["v53_overrun"]),
    ("pid_always", "(first ? rx_data[3:0] : 4'd0)", "rx_data[3:0]", ["v51_rx_frames", "v53_rx_errors_and_tags"]),
    ("same_clock_tick", "if (!dir && st == IDLE && start_ev) begin first <= 1'b1; st <= st_first; end", "if (!dir && st == IDLE && start_ev) begin first <= 1'b1; st <= st_first; if (tick) begin nb <= 5'd1; sr <= din; end end", ["v52_start_tick"]),
]]


# the rewritten timer and SerDes in the chip; they replace the first two of PUSH_MUTANTS, whose code is gone
Y = lambda n: (S, "test_spi", n)
Z = lambda n: (S, "test_i2c", n)
REPLACED = ("ch_cap_overwrites", "gate_no_rx")
CHIP_OPS_MUTANTS = [
    ("co_cap_overwrites", TM, "if (take && (last || !cpush)) capr", "if (take) capr", [C("v35_operators_and_tia")]),
    ("co_gate_no_rx", TOP, ".rx_en(started)", ".rx_en(1'b1)", [H("v99_start_gate")]),
    ("co_rx_gone_lane", TOP, ".rx_gone(op_gone[k])", ".rx_gone(op_gone[0])", [C("v35_operators_and_tia")]),
    ("co_cap_gone_lane", TOP, ".cap_gone(k < 2 && op_gone[8 + (k & 1)])", ".cap_gone(k < 2 && op_gone[8])", [C("v35_operators_and_tia")]),
    ("co_lost_serdes", TOP, "4'd0, s_lost}", "4'd0, 4'd0}", [C("v35_operators_and_tia")]),
    ("co_lost_capture", TOP, "{2'b00, t_clost[1:0], 4'd0, s_lost}", "{2'b00, 2'b00, 4'd0, s_lost}", [C("v35_operators_and_tia")]),
    ("co_level_trail", TM, "assign sout = {level, trail, lead};", "assign sout = {trail, level, lead};", [W("wiring")]),
    ("co_bstb_active", SD, "assign sout = {st != IDLE, bstb, dout};", "assign sout = {bstb, st != IDLE, dout};", [W("wiring")]),
    ("co_events", SD, "assign ev   = {ev1, ev0};", "assign ev   = {ev0, ev1};", [W("wiring")]),
    ("co_cap_words", TOP, "t_ev[0],\n     t_cap[1], t_cap[0]}", "t_ev[0],\n     t_cap[0], t_cap[1]}", [W("wiring")]),
    ("co_ev_words", TOP, "s_ev[3], s_ev[2], s_ev[1], s_ev[0], t_ev[5]", "s_ev[2], s_ev[3], s_ev[1], s_ev[0], t_ev[5]", [W("wiring")]),
    ("co_spi_mosi_late", SD, "if (dir) dout <= tx_bit;", "if (dir && !(nb == 5'd7)) dout <= tx_bit;", [Y("spi_modes_fast")]),
    ("co_spi_em", SD, "(em[1] & ~sin[1] & ptick)", "(em[1] & sin[1] & ~ptick)", [Y("spi_modes_fast")]),
    ("co_spi_pin_inv", "pins/gpio_bank.v", ".o_inv(inv[k])", ".o_inv(1'b0)", [Y("spi_modes_fast")]),
    ("co_spi_free_clock", TM, "tmode = c[40],", "tmode = 1'b0,", [Y("spi_queued_transfers")]),
    ("co_spi_abort", SD, "wire aborted  = (st != IDLE || more) && abort_ev;", "wire aborted  = 1'b0;", [Y("spi_abort_and_restart"), Y("spi_queued_transfers")]),
    ("co_i2c_dwell", "operators/op_tfsm.v", "assign step = srcs[ds];", "assign step = 1'b1;", [Z("i2c_fast_plus")]),
    ("co_i2c_fsm_state", "operators/op_tfsm.v", "wire [SW-1:0] ns = ent[SW-1:0];", "wire [SW-1:0] ns = ent[SW-1:0] & 5'd3;", [Z("i2c_fast_plus")]),
    ("co_i2c_ring", "operators/op_glue.v", "{sout[NC-2:0], sout[NC-1]}", "{sout[NC-1], sout[NC-2:0]}", [Z("i2c_fast_plus")]),
    ("co_i2c_nack_tag", SD, "{first, 1'b0, perr_n, ferr_n}", "{first, 1'b0, perr_n, ferr}", [Z("i2c_nack")]),
    ("co_i2c_ninth_bit", SD, "wire [3:0] jmax = !long ? lm1[3:0]", "wire [3:0] jmax = !long ? (dir && lm1[3] ? 4'd7 : lm1[3:0])", [Z("i2c_fast_plus")]),
    ("co_i2c_abort", SD, "(abort[1] & ctl_f)", "(1'b0 & ctl_f)", [Z("i2c_fast_plus"), Z("i2c_queued")]),
    ("co_words_6_7", TOP, "{20'd0, s_hd[1], 20'd0, s_hd[0]}", "{20'd0, s_hd[0], 20'd0, s_hd[1]}", [W("wiring_serdes_words")]),
    ("co_words_live", TOP, "20'd0, s_hd[0]}", "20'd0, g_s[0].u.sr}", [C("v35_operators_and_tia")]),
    ("co_tx_word_lane", TOP, "q_dout[(4 + k)*12 +: 12]", "q_dout[(4 + (k ^ 1))*12 +: 12]", [H("v99_start_gate")]),
]


FS, PM = "operators/op_tfsm.v", "operators/op_pm.v"
K = lambda n: (("small_top", ["ops/small_top.v"]), "test_small", n)
SMALL_MUTANTS = [
    ("sm_ev_at_entry", FS, "evq <= step & eev;", "evq <= eev;", [K("v57_fsm_walk")]),
    ("sm_no_restart", FS, "else if (cfg_we || tbl_we)", "else if (tbl_we)", [K("v57_fsm_restart")]),
    ("sm_table_addr", FS, "tbl_we && tbl_addr == e)", "tbl_we && tbl_addr[4:0] == e % 32)", [K("v57_fsm_walk")]),
    ("sm_index_geo2", "operators/op_tfsm_ix.v", "{s[4:0], code[0]}", "{s[4:0], 1'b0}", [K("v57_fsm_walk")]),
    ("sm_shift_msb", PM, "assign chain_bit_out = sr[W-1];", "assign chain_bit_out = sr[W-2];", [K("v59_match_chain")]),
    ("sm_chain_alone", PM, "(!ch || chain_match_in)", "1'b1", [K("v59_match_chain")]),
    ("sm_event_level", PM, "evq <= m & ~mq;", "evq <= m;", [K("v59_match_masks")]),
    ("sm_match_early", PM, "assign sout = mq;", "assign sout = m;", [K("v59_match_masks")]),
    ("sm_mask_bit", PM, "msk = c[W +: W];", "msk = {c[W+1 +: W-1], 1'b1};", [K("v59_match_masks")]),
]


def copy(name, edits, rtl):
    d = runner.OUT / f"mut_{name}"
    shutil.rmtree(d, ignore_errors=True); shutil.copytree(Path(rtl) / "src", d / "src")
    for f, old, new in edits:
        p = d / "src" / f; t = p.read_text()
        assert t.count(old) == 1, f"{name}: '{old}' found {t.count(old)} times in {f}"
        p.write_text(t.replace(old, new))
    return d


def main():
    p = argparse.ArgumentParser(); p.add_argument("filter", nargs="*")
    p.add_argument("--rtl", default=str(runner.ROOT)); p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2)); a = p.parse_args()
    pick = lambda n: not a.filter or any(x in n for x in a.filter)
    feat = runner.features(a.rtl); new = "SERDES" in feat
    chip = [m for m in PUSH_MUTANTS if not (new and m[0] in REPLACED)] + (CHIP_OPS_MUTANTS if new else []) if "PUSH" in feat else []
    work = [("mutant", n, [(f, o, w)], t) for n, f, o, w, t in MUTANTS + FIX_MUTANTS + SMALL_MUTANTS + (TIA2_MUTANTS if "TIA2" in runner.features(a.rtl) else []) + chip if pick(n)]
    work += [("fix", n, e, t) for n, e, t in NEXT if pick(n) and t]
    work += [("mutant", n, e, t + [ULS]) for n, e, t in TIMER_MUTANTS if "TIMER" in runner.features(a.rtl) and pick(n)]
    work += [("mutant", n, e, t) for n, e, t in SERDES_MUTANTS if "SERDES" in runner.features(a.rtl) and pick(n)]
    dirs = {n: copy(n, e, a.rtl) for _, n, e, _ in work}
    jobs = [(k, n, t) for k, n, _, tests in work for t in tests]
    # build once per copy and top, before the parallel runs share it
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(lambda x: runner.build(x[1], [x[2]], dirs[x[0]]), {(n, t[0][0], t[0][1][0]) for _, n, t in jobs}))
        env = dict(SEED=1, PROGRAMS=10, CLOCKS=2000, POOL_CLOCKS=12000)
        res = list(ex.map(lambda j: all(r[1] for r in runner.run(j[2][0][0], j[2][1], j[2][0][1], dirs[j[1]], j[2][2], env, tag=j[1])[0]), jobs))
    bad = 0
    for kind, n, _, _ in work:
        r = {t[2]: ok for (k, m, t), ok in zip(jobs, res) if m == n}
        good = not all(r.values()) if kind == "mutant" else all(r.values())
        bad += not good
        txt = ", ".join(f"{t} {'passes' if ok else 'fails'}" for t, ok in r.items())
        print(f"{'ok ' if good else 'BAD'} {kind} {n}: {txt}")
    print(f"{len(work) - bad} of {len(work)} as expected")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
