#!/usr/bin/env python3
"""Formal proofs with the SAT solver inside Yosys: base case and induction, so the result holds for runs of any length.

  dv/formal/prove.py [--rtl DIR]     the proof, then the same proof with a tighter bound and with planted bugs, which must fail
"""
import argparse, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
# every design: RTL file, module, property file, parameters, number of assertions that must reach the solver, texts to insert
def part(f, x): return f'\n`define PART_{x}\n`include "{f}"\n`undef PART_{x}\n'


POOL = dict(src="fifo_pool/fifo_pool.v", top="fifo_pool", n=6 + 12 * 6 + 4 * 2, par="NF 12 MODE 0 TXN 1 TXNM 15 PART 1 SKID 1",
            put=[("input                   clk, rst_n,", "input [4:0] who, input clk, rst_n,"), ("  genvar f;\n", "  genvar f;" + part("pool_props.v", "HEAD")),
                 ("        reg [AW:0] wcr, rcr, rp;\n", "        reg [AW:0] wcr, rcr, rp;" + part("pool_props.v", "TXN")), ("endmodule", part("pool_props.v", "END") + "endmodule")])
FAB = dict(src="fabric/tia_fabric.v", top="tia_fabric", n=8 + 4 * 2 + 0, par="LATCH 0",
           put=[("  input                    clk, rst_n,", "  input [1:0] ws, input [3:0] wf, input clk, rst_n,"), ("  // ---- command side\n", part("fabric_props.v", "HEAD")), ("endmodule", part("fabric_props.v", "END") + "endmodule")])
JOBS = [  # design, name, bound, (old, new) in the RTL, must it hold
    (POOL, "pool", 23, None, True),
    (POOL, "tighter_bound_22", 22, None, False),
    (POOL, "bug_rr_stuck", 23, ("rr <= (gidx == 2 * NF - 1) ? 0 : gidx + 1'b1;", "rr <= (gidx == 2 * NF - 1) ? 0 : gidx;"), False),
    (POOL, "bug_rr_wrap", 23, ("(gidx == 2 * NF - 1) ? 0 : gidx + 1'b1", "gidx + 1'b1"), False),
    (POOL, "bug_writes_first", 23, ("if (hit_a ? above[i] : req[i]) gidx = i;", "if (|wreq ? req[i] : hit_a ? above[i] : req[i]) gidx = i;"), False),
    (POOL, "bug_full_late", 23, ("assign full[f]  = used == size;", "assign full[f]  = used == size + 1'b1;"), False),
    (POOL, "bug_no_room", 23, ("+ infl) < SKID && !flush;", ") < SKID && !flush;"), False),
    (POOL, "bug_rewind_infl", 23, ("if (flush) cnt <= 0;", "if (1'b0) cnt <= 0;"), False),
    (POOL, "bug_release_all", 23, ("else if (rrelease[f] && !flush) rcr <= rp;", "else if (rrelease[f] && !flush) rcr <= wr;"), False),
    (POOL, "bug_uncommitted", 23, ("wire [AW:0] avail = wc - rd;", "wire [AW:0] avail = wr - rd;"), False),
    (FAB, "fabric", 0, None, True),
    (FAB, "bug_no_hold", 0, ("wire [NF-1:0]    hold = REG ? f_push & ~push_gone : {NF{1'b0}};", "wire [NF-1:0]    hold = {NF{1'b0}};"), False),
    (FAB, "bug_overwrite", 0, ("hold[k] ? f_din[k*12 +: 12] : din[k*12 +: 12]", "(hold[k] && !(|t_any)) ? f_din[k*12 +: 12] : din[k*12 +: 12]"), False),
    (FAB, "bug_no_flag", 0, ("if (seen[fp] || hold[fp]) lost[fp] = 1'b1;", "if (hold[fp]) lost[fp] = 1'b1;"), False),
    (FAB, "bug_stall_all", 0, ("assign stall[k] = REG && (t_any[k] || w1 || own);", "assign stall[k] = REG && ((|t_any) || w1 || own);"), False),
    (FAB, "bug_stall_short", 0, ("own <= REG && (kept[k] || (own && hold16[of]));", "own <= REG && kept[k];"), False),
    (FAB, "bug_stall_long", 0, ("own <= REG && (kept[k] || (own && hold16[of]));", "own <= REG && (kept[k] || own);"), False),
    (FAB, "bug_high_slot", 0, ("for (s = SLOTS - 1; s >= 0; s = s - 1) begin", "for (s = 0; s < SLOTS; s = s + 1) begin"), False),
]


def prove(job, rtl, out):
    D, name, bound, edit, holds = job
    d = out / name; d.mkdir(parents=True, exist_ok=True); s = (rtl / "src" / D["src"]).read_text()
    if edit: assert s.count(edit[0]) == 1, (name, s.count(edit[0])); s = s.replace(*edit)
    for a, b in D["put"]:
        assert s.count(a) == 1, a; s = s.replace(a, b)
    (d / "rtl.v").write_text(s)
    x = D["par"].split(); par = " ".join(f"-set {k} {v}" for k, v in zip(x[::2], x[1::2]))
    ys = f"""read_verilog -formal -sv -noautowire -DBOUND={bound} -I{HERE} {d}/rtl.v {rtl}/src/common/tia_store.v {HERE}/sram_free.v
chparam {par} {D['top']}
prep -top {D['top']} -flatten
select -assert-count {D['n']} t:$assert t:$check r:FLAVOR=assert %i %u
delete t:RM_IHPSG13*
async2sync
opt_clean
sat -tempinduct -prove-asserts -set-assumes -seq 1 -maxsteps {4 if holds else 5} -timeout 200 -verify {D['top']}"""
    (d / "run.ys").write_text(ys); t = time.time()
    r = subprocess.run(["yosys", "-ql", str(d / "log.txt"), str(d / "run.ys")], capture_output=True, text=True, env=dict(os.environ, TMPDIR=str(d)))
    log = (d / "log.txt").read_text(); ok = r.returncode == 0 and "Induction step proven: SUCCESS!" in log
    why = "proven" if ok else "refuted from reset" if "BASE CASE" in log.upper() and "model found for base case" in log else "not provable by induction" if "maximum number of time steps" in log.lower() else "ERROR " + (r.stderr or log)[-300:]
    return name, holds, ok, why, time.time() - t


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--rtl", default=str(HERE.parents[1])); a.add_argument("--jobs", type=int, default=5); a.add_argument("filter", nargs="*"); a = a.parse_args()
    out = HERE.parent / "build/formal"; bad = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for n, h, ok, why, t in ex.map(lambda j: prove(j, Path(a.rtl).resolve(), out), [j for j in JOBS if not a.filter or any(f in j[1] for f in a.filter)]):
            good = ok == h and not why.startswith("ERROR"); bad += not good; print(f"{'ok ' if good else 'BAD'} {n}: {why} ({t:.0f} s)", flush=True)
    sys.exit(bool(bad))
