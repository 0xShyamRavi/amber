#!/usr/bin/env python3
"""Formal proofs with the SAT solver inside Yosys: base case and induction, so the result holds for runs of any length.

  dv/formal/prove.py [--rtl DIR]     the proof, then the same proof with a tighter bound and with planted bugs, which must fail
"""
import argparse, os, re, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
HERE = Path(__file__).resolve().parent
POOL, ASSERTS = "fifo_pool/fifo_pool.v", 6 + 12 * 6 + 4 * 2                # every assertion must reach the solver
JOBS = [  # name, bound, (old, new) in the RTL, must it hold
    ("pool", 23, None, True),
    ("tighter_bound_22", 22, None, False),
    ("bug_rr_stuck", 23, ("rr <= (gidx == 2 * NF - 1) ? 0 : gidx + 1'b1;", "rr <= (gidx == 2 * NF - 1) ? 0 : gidx;"), False),
    ("bug_rr_wrap", 23, ("(gidx == 2 * NF - 1) ? 0 : gidx + 1'b1", "gidx + 1'b1"), False),
    ("bug_writes_first", 23, ("if (hit_a ? above[i] : req[i]) gidx = i;", "if (|wreq ? req[i] : hit_a ? above[i] : req[i]) gidx = i;"), False),
    ("bug_full_late", 23, ("assign full[f]  = used == size;", "assign full[f]  = used == size + 1'b1;"), False),
    ("bug_no_room", 23, ("+ infl) < SKID && !flush;", ") < SKID && !flush;"), False),
    ("bug_rewind_infl", 23, ("if (flush) cnt <= 0;", "if (1'b0) cnt <= 0;"), False),
    ("bug_release_all", 23, ("else if (rrelease[f] && !flush) rcr <= rp;", "else if (rrelease[f] && !flush) rcr <= wr;"), False),
    ("bug_uncommitted", 23, ("wire [AW:0] avail = wc - rd;", "wire [AW:0] avail = wr - rd;"), False),
]


def part(x): return f'\n`define PART_{x}\n`include "pool_props.v"\n`undef PART_{x}\n'


def prove(job, rtl, out):
    name, bound, edit, holds = job
    d = out / name; d.mkdir(parents=True, exist_ok=True); s = (rtl / "src" / POOL).read_text()
    if edit: assert s.count(edit[0]) == 1, (name, s.count(edit[0])); s = s.replace(*edit)
    for a, b in (("input                   clk, rst_n,", "input [4:0] who, input clk, rst_n,"), ("  genvar f;\n", "  genvar f;" + part("HEAD")),
                 ("        reg [AW:0] wcr, rcr, rp;\n", "        reg [AW:0] wcr, rcr, rp;" + part("TXN")), ("endmodule", part("END") + "endmodule")):
        assert s.count(a) == 1, a; s = s.replace(a, b)
    (d / "pool.v").write_text(s)
    ys = f"""read_verilog -formal -sv -noautowire -DBOUND={bound} -I{HERE} {d}/pool.v {rtl}/src/common/tia_store.v {HERE}/sram_free.v
chparam -set NF 12 -set MODE 0 -set TXN 1 -set TXNM 15 -set PART 1 -set SKID 1 fifo_pool
prep -top fifo_pool -flatten
select -assert-count {ASSERTS} t:$assert t:$check r:FLAVOR=assert %i %u
delete t:RM_IHPSG13*
async2sync
opt_clean
sat -tempinduct -prove-asserts -set-assumes -seq 1 -maxsteps {4 if holds else 5} -timeout 200 -verify fifo_pool"""
    (d / "run.ys").write_text(ys); t = time.time()
    r = subprocess.run(["yosys", "-ql", str(d / "log.txt"), str(d / "run.ys")], capture_output=True, text=True, env=dict(os.environ, TMPDIR=str(d)))
    log = (d / "log.txt").read_text(); ok = r.returncode == 0 and "Induction step proven: SUCCESS!" in log
    why = "proven" if ok else "refuted from reset" if "BASE CASE" in log.upper() and "model found for base case" in log else "not provable by induction" if "maximum number of time steps" in log.lower() else "ERROR " + (r.stderr or log)[-300:]
    return name, holds, ok, why, time.time() - t


if __name__ == "__main__":
    a = argparse.ArgumentParser(); a.add_argument("--rtl", default=str(HERE.parents[1])); a.add_argument("--jobs", type=int, default=5); a.add_argument("filter", nargs="*"); a = a.parse_args()
    out = HERE.parent / "build/formal"; bad = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for n, h, ok, why, t in ex.map(lambda j: prove(j, Path(a.rtl).resolve(), out), [j for j in JOBS if not a.filter or any(f in j[0] for f in a.filter)]):
            good = ok == h and not why.startswith("ERROR"); bad += not good; print(f"{'ok ' if good else 'BAD'} {n}: {why} ({t:.0f} s)", flush=True)
    sys.exit(bool(bad))
