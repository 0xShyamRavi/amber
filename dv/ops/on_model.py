#!/usr/bin/env python3
"""Runs checks_small.py on the architect's model (AMBER_MODEL), and shows with planted bugs that the checks can fail.
Until the RTL of these operators is rebuilt, this checks the model against the datasheet."""
import asyncio, os, re, sys, traceback, types
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.environ.get("AMBER_MODEL", "/mnt/c/Users/Shyam/Documents/Project/Amber/amber_python")]
import checks_small as C
from amber2.ops import operators
SRC = open(operators.__file__).read()


class Unit:
    def __init__(self, kind, mod):
        self.k, self.m = kind, {"run": lambda: mod.RunCounter("r"), "glue": lambda: mod.GlueArray(), "lin": lambda: mod.LinearUnit("l")}[kind]()

    async def cfg(self, words):
        for a, v in words.items(): self.m.cfg(a, v)
        self.m.reset()

    async def write(self, a, v): self.m.cfg(a, v)

    async def clock(self, **i):
        m = self.m
        if self.k == "glue":
            m.clock([i["a"] >> c & 1 for c in range(6)], [i["b"] >> c & 1 for c in range(6)]); return {"out": sum(v << c for c, v in enumerate(m.out))}
        m.clock(**i); return {n: int(getattr(m, n)) for n in ("dout", "sstb", "ev0", "ev1") if hasattr(m, n)}


def run(kind, src=None):
    mod = operators
    if src: mod = types.ModuleType("amber2.ops.mut"); mod.__package__ = "amber2.ops"; mod.__file__ = operators.__file__; sys.modules["amber2.ops.mut"] = mod; exec(compile(src, "mut", "exec"), mod.__dict__)
    res = {}
    for f in C.CHECKS[kind]:
        try: asyncio.run(f(Unit(kind, mod))); res[f.__name__] = None
        except Exception as e: res[f.__name__] = f"{type(e).__name__}: {str(e)[:260]} (line {traceback.extract_tb(e.__traceback__)[-1].lineno})"
    return res


MUTANTS = [("run", "old >= N", "old == N"), ("run", "self.cnt = min(self.cnt + 1, M16)\n                else", "self.cnt = (self.cnt + 1) & M16\n                else"),
           ("run", "if din == self.prev:\n                        ev1 = 1", "if din != self.prev:\n                        ev1 = 1"), ("run", "self.cnt = 1 if val == 0 else int(bit == (val & 1))", "self.cnt = 0"),
           ("run", "                sstb = 1  ", "                sstb = tsel  "), ("run", "if mode in (1, 2):\n                        self.stuff = 1", "if mode == 1:\n                        self.stuff = 1"), ("glue", "(c - 1) % self.n", "max(c - 1, 0)"), ("glue", "i1 = self.ad[c] if dly else nin", "i1 = nin"),
           ("glue", "if (not ensel) or b[c]:", "if True:"), ("glue", "self.q[c] if oreg else l", "l"),
           ("lin", "self.ev0 = int(self.r == res)", "self.ev0 = int(self.r == res and s)"), ("lin", "elif mode == 2 or s:", "elif s:"),
           ("lin", "if init_r:", "if init:"), ("lin", "(mode == 3 and not init)", "(mode == 3 and init)"), ("lin", "& 1) ^ xout", "& 1)")]


if __name__ == "__main__":
    bad = 0; known = set()                                      # checks that wait for an answer
    for k in C.CHECKS:
        for n, e in run(k).items(): bad += e is not None and n not in known; print("pass  " if e is None else "known " if n in known else "FAIL  ", n, e or "")
    if not bad:
        for k, a, b in MUTANTS:
            assert SRC.count(a) == 1, (a, SRC.count(a)); r = run(k, SRC.replace(a, b)); c = [n for n, e in r.items() if e and n not in known]
            bad += not c; print("ok     bug caught by" if c else "BAD    not caught:", ", ".join(c), "|", re.sub(r"\s+", " ", b))
    sys.exit(bool(bad))
