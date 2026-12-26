#!/usr/bin/env python3
"""Regression runner: every test is its own simulator process, several at a time.

  dv/run.py [name-filter ...] [--seeds N] [--jobs J] [--programs P] [--rtl DIR] [--vcd] [-v]

--programs   lockstep programs per seed (each 2,000 clocks)
--rtl        run on another copy of the repo (its src/), for example a design branch
--gates      netlist of the RTL in --rtl: runs beside it in the chip tests, all outputs compared; the load goes over SPI
--spec       do not excuse the known failures listed in known_failures.txt
--vcd        write a waveform per test (one test at a time is sensible)
Exit code 0 only if every test passed or is a known failure that still fails. Logs: dv/build/<top>_<hash>/run_*/log.txt
"""
import argparse, os, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / "common"))
import runner

TFP = ("tfp_top", ["tfp/tfp_top.v"])
SOC = ("soc_top", ["soc/soc_top.v"])
OPS = {"test_timer": ("timer_top", ["ops/timer_top.v"]), "test_serdes": ("serdes_top", ["ops/serdes_top.v"]), "test_small": ("small_top", ["ops/small_top.v"])}


LONG = {"v72_map_mapped_first", "v72_map_reverse", "v80_state_after_load_soft_reset", "xbar_select_sweep", "v22_waiting_entry", "v23_rewind_fifo_0_1", "v23_rewind_fifo_2_3"}


NEEDS = {"test_actions": "TIA2", "test_push": "PUSH", "test_push_chip": "PUSH", "test_timer": "TIMER", "test_serdes": "SERDES", "test_spi": "SERDES", "test_i2c": "SERDES", "test_gates": "GATES"}        # benches for features that not every RTL has


def names(path):
    lines = (runner.DV / path).read_text().splitlines()
    return [lines[i + 1].split("def ")[1].split("(")[0] for i, l in enumerate(lines) if l.startswith("@cocotb.test")]


def jobs(a):
    out = []
    for seed in range(1, a.seeds + 1):
        for chunk in range(0, a.programs, 10):
            out.append((TFP, "test_lockstep", "lockstep", dict(SEED=seed, FIRST=chunk, PROGRAMS=min(10, a.programs - chunk))))
        for top, d in ((TFP, "tfp"), (SOC, "soc"), (None, "ops")):
            for f in sorted((runner.DV / d).glob("test_*.py")):
                if f.stem == "test_lockstep" or f.stem in NEEDS and NEEDS[f.stem] not in runner.features(a.rtl): continue
                for n in names(f"{d}/{f.name}"):
                    if seed == 1 or "SEED" in f.read_text().split(f"def {n}(")[1].split("@cocotb.test")[0] or "rng(" in f.read_text().split(f"def {n}(")[1].split("@cocotb.test")[0]:
                        out.append((top or OPS[f.stem], f.stem, n, dict(SEED=seed)))
    out.sort(key=lambda j: j[2] not in LONG)          # longest first, so that the jobs pack well
    return [j for j in out if not a.filter or any(x in f"{j[1]}.{j[2]}" for x in a.filter)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("filter", nargs="*"); p.add_argument("--seeds", type=int, default=1)
    p.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    p.add_argument("--programs", type=int, default=20); p.add_argument("--rtl", default=str(runner.ROOT))
    p.add_argument("--spec", action="store_true"); p.add_argument("--vcd", action="store_true"); p.add_argument("-v", action="store_true")
    p.add_argument("--gates", help="gate-level netlist (nl) of the RTL in --rtl: runs beside it in every chip test")
    p.add_argument("--ci", action="store_true", help="exactly the tests of ci_tests.txt: they need no reference model")
    a = p.parse_args(); runner.GATES = a.gates
    if a.ci:
        want = set((runner.DV / "ci_tests.txt").read_text().split()); a.programs = 0; js = [j for j in jobs(a) if f"{j[1]}.{j[2]}" in want]
        gone = want - {f"{j[1]}.{j[2]}" for j in js}
        if gone: sys.exit(f"tests of ci_tests.txt that do not exist or cannot run on this RTL: {sorted(gone)}")
    else: js = jobs(a)
    t0, bad, cov, kn = time.time(), [], {}, 0
    known = {} if a.spec else dict(l.split(None, 1) for l in (runner.DV / "known_failures.txt").read_text().splitlines() if l and l[0] != "#")
    if not a.vcd:
        for top in {j[0][0]: j[0] for j in js}.values(): runner.build(*top, rtl=a.rtl)

    def one(j):
        (top, extra), mod, test, env = j
        tag = "_".join(str(v) for v in env.values())
        vcd = str(runner.OUT / f"{test}_{tag}.vcd") if a.vcd else None
        t = time.time()
        return j, *runner.run(top, mod, extra, a.rtl, test, env, vcd, tag=tag), time.time() - t

    with ThreadPoolExecutor(a.jobs) as ex:
        for (_, mod, test, env), res, log, work, dt in ex.map(one, js):
            ok = all(r[1] for r in res)
            why = known.get(test)
            word = ("pass " if ok else "FAIL ") if not why else ("FIXED" if ok else "known")
            print(f"{word}  {mod}.{test} {' '.join(f'{k}={v}' for k, v in env.items())} ({dt:.0f} s){'  ' + why if why else ''}", flush=True)
            for l in log.splitlines():
                if "RESULT" in l: print("        " + l.split("RESULT ")[1])
                if l.startswith("COV "):
                    k, v = l[4:].rsplit(" = ", 1); cov[k] = cov.get(k, 0) + int(v)
            if why:
                kn += 1; continue
            if not ok:
                bad.append(f"{mod}.{test}")
                print("\n".join("        " + l.strip() for l in log.splitlines() if "Error" in l or "TIMEOUT" in l)[:900] + f"\n        {work}/log.txt")
    if cov and a.v:
        print("lockstep coverage:"); [print(f"  {k:32s} {cov[k]}") for k in sorted(cov)]
    print(f"{len(js) - len(bad) - kn} passed, {len(bad)} failed, {kn} on the known list, {time.time() - t0:.0f} s")
    sys.exit(bool(bad))


if __name__ == "__main__":
    main()
