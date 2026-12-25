#!/usr/bin/env python3
"""Can the checks fail, and can they pass? Runs tests on edited scratch copies of src/.

  dv/mutation/mutate.py [name-filter ...] [--jobs J]

MUTANTS: one deliberate bug each; at least one of the listed tests must fail.
FIXES:   a trial correction of a known bug; the listed tests, which fail on G1, must pass.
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

MUTANTS = [
    ("eng_early_fire", E, "assign g[w] = (&ld[w:0])", "assign g[w] = ld[w]", [LS]),
    ("eng_no_abort", E, "wire abort_r      = rleft != 0 && sc[rslot];", "wire abort_r      = 1'b0;", [LS, D("v4d_abort_and_chain")]),
    ("eng_prio_ignored", E, "if (pend[a] && prio[a*2 +: 2] > pmax)", "if (1'b0)", [LS, D("v4a_priority_order")]),
    ("eng_rr_stuck", E, "rr <= (gslot + 1) % SLOTS;", "rr <= 0;", [LS, D("v4b_round_robin")]),
    ("eng_ack_early", E, "halt_req[sa] && !(rd_v && rd_slot == sa)", "halt_req[sa] && !(1'b0 && rd_slot == sa)", [LS, D("v8_halt")]),
    ("eng_consume_late", "tia/tia_top.v", ".consume(consume_c[63:0])", ".consume(consume[63:0])", [LS, D("v1_event_to_fire"), D("v5_event_with_consume")]),
    ("ev_consume_beats_new", V, "else        ev_q <= ev_in | (ev_q & ~(consume | evclr) & lm);", "else        ev_q <= (ev_in | (ev_q & lm)) & ~((consume | evclr) & lm);", [LS, D("v5_event_with_consume")]),
    ("ev_ovf_on_consume", V, "|(ev_in & ev_q & lm & ~consume & ~evclr)", "|(ev_in & ev_q & lm & ~evclr)", [LS, D("v5_event_with_consume")]),
    ("ev_ovf_never", V, "|(ev_in & ev_q & lm & ~consume & ~evclr)", "1'b0", [D("v6_overflow")]),
    ("alu_shr_wide", "tia/tia_alu.v", "4'd8: y = a >> b[SH-1:0];", "4'd8: y = a >> b;", [LS]),
    ("cmp_ge_gt", "tia/tia_regcmp.v", "default: r = (a >= b);", "default: r = (a > b);", [D("compare_unit")]),
    ("fab_upper_slot_wins", B, "for (s = SLOTS - 1; s >= 0; s = s - 1) begin", "for (s = 0; s < SLOTS; s = s + 1) begin", [D("push_same_fifo")]),
    ("pool_full_late", F, "assign full[f]  = used == size;", "assign full[f]  = used == size + 1;", [D("v9a_pool_random"), D("v9b_pop_rate_and_capacity")]),
    ("pool_commit_beats_drop", F, "if (wcommit[f] && !wdrop[f]) wcr <= wr;", "if (wcommit[f]) wcr <= wr;", [D("v9c_txn_controls")]),
    ("pool_rewind_prefetch", F, "({1'b0, cnt} + infl) < SKID && !flush;", "({1'b0, cnt} + infl) < SKID;", [LS, D("v9a_pool_random"), D("v9c_txn_controls")]),
    ("pool_rewind_keeps_head", F, "if (flush) cnt <= 0;", "if (1'b0) cnt <= 0;", [D("v9c_txn_controls"), D("v9a_pool_random")]),
    ("pool_release_none", F, "if (rrelease[f] && !flush) rcr <= rp;", "", [D("v9b_pop_rate_and_capacity")]),
    ("spi_len_ignored", SPI, "lm1 <= rx[2:0]; wb <= 0;", "lm1 <= rx[2:0] | 1; wb <= 0;", [H("v70_write_lengths")]),
    ("spi_no_restart", SPI, "if (start) begin bcnt <= 0;", "if (start) begin", [H("v71_abort")]),
    ("spi_ovf_clears_never", SPI, "& ~rx; ovf <= 0; end", "& ~rx; end", [H("v74_push")]),
    ("spi_pend_no_edge", SPI, "pend  <= pend | (irq_src & ~src_q);", "pend  <= pend | irq_src;", [H("v78_interrupts")]),
    ("cfg_region_wide", "config/amber_cfg.v", "4'd0, 4'd0, 4'd0, 4'd3, 4'd5", "4'd4, 4'd0, 4'd0, 4'd3, 4'd5", [H("v72_map_mapped_first")]),
    ("ctl_quiesced_any", CT, "((halt_ack & hreq) == hreq)", "1'b1", [H("v77_quiesced")]),
    ("ctl_slot_halt_all", CT, "| ctrl[7:4];", "| {4{|ctrl[7:4]}};", [H("v77_halt")]),
    ("top_lmux_swap", TOP, "sp[k], f_so[k], act};\n      assign li_src[(5*k+1)", "sp[k], act, f_so[k]};\n      assign li_src[(5*k+1)", [W("wiring")]),
    ("top_ev_order", TOP, "t_ev[5], t_ev[4], t_ev[3], t_ev[2], t_ev[1], t_ev[0]};", "t_ev[4], t_ev[5], t_ev[3], t_ev[2], t_ev[1], t_ev[0]};", [W("wiring")]),
    ("top_rdback_shift", TOP, "{21'd0, f_so, f_ev", "{20'd0, f_so, f_ev, 1'b0", [W("wiring")]),
    ("top_word1", TOP, "t_ovf, t_busy, t_ready, t_fire", "t_ovf, t_busy, t_fire, t_ready", [W("wiring_events_status")]),
    ("pin_od_drives", "pins/gpio_pin.v", "q  <= (mode == 3) ? 1'b0 : v;", "q  <= v;", [P("output_modes")]),
    ("pin_set_wins", "pins/pin_setclr.v", "sr <= (sr | set) & ~clr;", "sr <= (sr & ~clr) | set;", [P("set_clear")]),
    ("codec_ls_rx", "pins/pair_codec.v", "((j & ~ls) | (k & ls))", "j", [P("codec_usb")]),
]
M1 = (TOP, ".cfg_we(we[4]), .cfg_addr(ca[3:0]),", ".cfg_we(we[4]), .cfg_addr({1'b0, ca[2:0]}),")
M2 = (TOP, ".cfg_we(we[1]), .cfg_addr(ca),", ".cfg_we(we[1] && !ca11[6]), .cfg_addr(ca),")
FIXES = [
    ("DV-01+02", [M1, M2], [H("v72_map_mapped_first"), H("v72_map_reverse"), H("v72_local_mux_write"), H("v72_xbar_alias")]),
    ("DV-05", [("pins/pair_codec.v", "reg rxd, se0, se0_p, rd_p;", "reg rxd, se0, se0_p, rd_p, s1_p;"),
               ("pins/pair_codec.v", "(mode == 1) ? s1 :", "(mode == 1) ? (s1 & ~s1_p) :"),
               ("pins/pair_codec.v", "  assign p_val = v; assign p_oe = oe;", "  always @(posedge clk or negedge rst_n) if (!rst_n) s1_p <= 0; else s1_p <= s1;\n  assign p_val = v; assign p_oe = oe;")], [P("codec_se1_event")]),
    ("H1", [(SPI, "              if (!empty[x[PW-1:0]]) pop[x[PW-1:0]] <= 1'b1;\n", ""),
            (SPI, "              tx <= pbuf[7:0]; popst <= 0;", "              tx <= pbuf[7:0]; popst <= 0; if (pvalid) pop[x[PW-1:0]] <= 1'b1;")],
     [H("v75_pop_exact_frames"), H("v75_pop_single"), H("v75_pop_until_empty")]),
    ("H5", [(CT, "else if (ctrl_we) begin ctrl <= ctrl_wdata[8:0] & 9'h1fd;", "else if (ctrl_we) begin ctrl <= ctrl_wdata[8:0] & (ctrl_wdata[1] ? 9'h1fc : 9'h1fd);")], [H("v77_soft_reset")]),
    ("G-D4", [("pins/gpio_pin.v", "cnt == cfg[1:0] - 1", "cnt == cfg[1:0]")], [P("v81_filter")]),
]


def copy(name, edits):
    d = runner.OUT / f"mut_{name}"
    shutil.rmtree(d, ignore_errors=True); shutil.copytree(runner.ROOT / "src", d / "src")
    for f, old, new in edits:
        p = d / "src" / f; t = p.read_text()
        assert t.count(old) == 1, f"{name}: '{old}' found {t.count(old)} times in {f}"
        p.write_text(t.replace(old, new))
    return d


def main():
    p = argparse.ArgumentParser(); p.add_argument("filter", nargs="*")
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2)); a = p.parse_args()
    pick = lambda n: not a.filter or any(x in n for x in a.filter)
    work = [("mutant", n, [(f, o, w)], t) for n, f, o, w, t in MUTANTS if pick(n)] + [("fix", n, e, t) for n, e, t in FIXES if pick(n) and t]
    dirs = {n: copy(n, e) for _, n, e, _ in work}
    jobs = [(k, n, t) for k, n, _, tests in work for t in tests]
    # build once per copy and top, before the parallel runs share it
    with ThreadPoolExecutor(a.jobs) as ex:
        list(ex.map(lambda x: runner.build(x[1], [x[2]], dirs[x[0]]), {(n, t[0][0], t[0][1][0]) for _, n, t in jobs}))
        env = dict(SEED=1, PROGRAMS=8, CLOCKS=1500, POOL_CLOCKS=12000)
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
