"""Random TIA programs as raw config, and random stimulus. Legal and illegal programs: every op code
0-15, any pre-select, index counts up to 6, consumes on level positions."""
import os
from amber2.tia import isa

TIA2, PUSH = ("TIA2" in os.environ.get("DV_FEATURES", "")), ("PUSH" in os.environ.get("DV_FEATURES", ""))          # R-ISA and R-HA are in the RTL


class Prog:
    pass


def program(r, wild):
    """wild: allow what the assembler rejects."""
    p = Prog()
    p.nstates = r.randint(1, 8)
    p.psel = [[0] * 16 for _ in range(4)]
    for s in range(4):
        for j in range(16):
            p.psel[s][j] = r.choice([r.randrange(35), r.randrange(35), r.randrange(35, 47),
                                     r.randrange(47, 63), 63, r.randrange(64, 80)])
    p.evmode = (1 << 35) - 1 | (r.getrandbits(16) << 47)
    if TIA2: p.evmode |= r.choice([0, 0xFFF, r.getrandbits(12)]) << 35      # head-arrival events
    if wild:
        p.evmode ^= r.getrandbits(64) & r.getrandbits(64)
        p.evmode &= (1 << 64) - 1
    p.cu = [isa.cu_word(r.randrange(8), r.choice(["==", "!=", "<", ">="]), r.choice([0, 1, 3, 255, r.randrange(256)]),
                        r.choice([None, r.randrange(8)]), r.choice([255, 15, 1, r.randrange(256)])) for _ in range(4)]
    p.prio = [r.randrange(4) for _ in range(4)] if r.random() < .7 else [r.randrange(4)] * 4
    p.gtm = [isa.gtm_word(r.randrange(12), r.choice([0, 1, 2, 3, r.randrange(16)]), r.random() < .9) for _ in range(16)]
    p.gsel = [r.randrange(32) for _ in range(16)]
    p.mem, idx, a = {}, [0] * 86, 0
    for s in range(4):
        for st in range(32):
            if st < p.nstates and a < 160:
                n = r.choice([1, 2, 3, 4, 4, 4] + ([0, 5, 6] if wild else []))
                for _ in range(n):
                    p.mem[a] = rule(r, p, s, wild, st); a += 1
                e = isa.index_entry(a - n, n)
            else:
                e = 0
            w, o = divmod(s * 32 + st, 3)
            idx[w] |= e << (16 * o)
    p.mem.update({170 + i: idx[i] for i in range(43)})
    return p


def rule(r, p, s, wild, st):
    q = isa.Rule(valid=int(r.random() > .03))
    depth = isa.NPSV[s] + (2 if wild and s > 1 else 0)
    def cond():
        k = r.random()
        if k < .55: sel = 16 + r.randrange(depth)
        elif k < .7: sel = 0
        else: sel = r.randrange(16)
        pol = int(r.random() < .3) if sel else int(r.random() < .02)
        cons = 0
        if sel >= 16:
            g = p.psel[s][sel - 16]
            if g < 64 and (p.evmode >> g) & 1 and not pol: cons = int(r.random() < .85)
            if wild and r.random() < .2: cons ^= 1
        return sel, pol, cons
    q.sel0, q.pol0, q.cons0 = cond()
    q.sel1, q.pol1, q.cons1 = cond() if r.random() < .6 else (0, 0, 0)
    q.ns = r.randrange(p.nstates)
    paced = any(c and sel >= 16 for sel, c in ((q.sel0, q.cons0), (q.sel1, q.cons1)))
    if not paced and r.random() < .95:       # free-running rule: leave the state, so that a program
        q.ns = (st + 1 + r.randrange(max(1, p.nstates - 1))) % p.nstates     # does not hang in it
        if p.nstates == 1: q.valid = int(r.random() < .1)
    q.a_op = r.randrange(9) if r.random() < .85 else r.randrange(16)
    q.a_imm_form, q.a_dst, q.a_src = r.getrandbits(1), r.choice([0, 0, 1, 2, 3, r.randrange(8)]), r.randrange(16)
    q.a_imm = r.choice([0, 1, 1, r.randrange(256)])
    q.b_op = r.choice([0, 0, 1, 2, 2, 3, 4, 5, 6, 7])
    q.b_tgt = r.randrange(12) if q.b_op in (1, 2) and r.random() < .95 else r.randrange(32)
    if TIA2:
        if r.random() < .45: q.a_op = r.randrange(9, 16)
        # left undefined by R-ISA: FIFO numbers above 11, transactions on FIFO 4-15, pin 15, two pushes
        f = r.randrange(12)
        if q.a_op in (9, 10, 11): q.a_imm = r.randrange(16) << 4 | f
        if q.a_op == 10 and q.a_imm_form: q.a_src, q.a_imm = f, r.randrange(256)
        if q.a_op == 11: q.a_src = r.randrange(12)
        if q.a_op == 12: q.a_imm = r.randrange(4)
        if q.a_op == 14: q.a_imm = r.randrange(2) << 4 | r.randrange(15)
        if q.a_op in (10, 11) and q.b_op == 2: q.b_op = r.choice([0, 1, 3, 4, 5, 6])
        if q.b_op in (1, 2): q.b_tgt %= 12
    return q.encode()


class Stim:
    """Random operator, host and pin activity with a random density per run. A push port is either
    a one-clock pulse (G1 operators) or held until ready (host)."""

    def __init__(self, r):
        self.r = r
        self.pe, self.pg = r.choice([.01, .05, .2, .6]), r.choice([.01, .1, .5])
        self.pp, self.po = r.choice([.005, .03, .15]), r.choice([.005, .03, .15])
        self.pt, self.ph = r.choice([0, .002, .02, .1]), r.choice([0, 0, .002, .01])
        self.held, self.halt, self.caps = {}, 0, 0

    def next(self, ready):
        r, o = self.r, {}
        o["op_ev"] = sum(1 << r.randrange(35) for _ in range(1)) if r.random() < self.pe else 0
        if r.random() < self.pe * .3: o["op_ev"] |= r.getrandbits(35)
        o["gp_src"] = 1 << r.randrange(32) if r.random() < self.pg else 0
        if r.random() < .01: self.caps = r.getrandbits(32)
        o["caps"] = self.caps
        for f in list(self.held):
            if (ready >> f) & 1 or not (PUSH or 4 <= f <= 7): del self.held[f]
        for f in range(12):
            if f not in self.held and r.random() < self.pp:
                self.held[f] = r.choice([0, 1, 2, 3, r.randrange(16)]) << 8 | r.randrange(256)
        o["x_push"] = sum(1 << f for f in self.held)
        o["x_din"] = sum(d << (12 * f) for f, d in self.held.items())
        o["x_pop"] = sum(1 << f for f in range(12) if r.random() < self.po)
        for n in ("x_wc", "x_wd", "x_rr", "x_rw"):
            o[n] = r.randrange(16) if r.random() < self.pt * (1 if n in ("x_wc", "x_rr") else .3) else 0
        if r.random() < self.ph: self.halt = r.choice([15, r.randrange(16)])
        elif self.halt and r.random() < .05: self.halt = 0
        o["halt_req"] = self.halt
        o["ovf_clr"] = int(r.random() < .02)
        o["start"] = int(r.random() < .0005)
        return o
