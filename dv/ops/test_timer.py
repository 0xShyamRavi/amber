"""Timer and prescaler at unit level: V-50, V-104. Expected values come from the operators datasheet v0.8 (3.2 to 3.5),
worked out here as counts of ticks. Time zero is a reset (the configuration survives it), so that only the V-104 tests
depend on what a `trig` restart does in its own clock. `lockstep_timer` is the second check, against the model."""
import os, random
import cocotb
from cocotb.triggers import Timer
from amber2.ops.operators import Prescaler, Timer as Model
from tfp_lib import u

SEED = int(os.environ.get("SEED", 1))
rng = lambda n: random.Random(f"{SEED}.{n}")
RATE, CLOCK, RESYNC, GATE, PULSE, CAPTURE, TIMEOUT = range(7)
FIELDS = dict(mode=0, esel=3, gpol=5, oneshot=6, psel=7, tmode=8, wclk=9, cpush=10)
LEAD, TRAIL, LEVEL, EV0, EV1 = 1, 2, 4, 8, 16
word2 = lambda **k: sum(v << FIELDS[n] for n, v in k.items())


class B:
    def __init__(self, dut):
        self.d, self.v, self.ready = dut, {}, False
        for n in ("clk", "rst_n", "we", "addr", "wdata", "a_in", "b_in", "cap_en", "gone"): self.set(**{n: 0})
        self.set(cap_en=1)

    def set(self, **k):
        for n, v in k.items():
            if self.v.get(n) != v: getattr(self.d, n).value = v; self.v[n] = v

    async def clock(self, sample=True, **k):
        """One clock: inputs, then the outputs of this clock (registered: caused by earlier clocks), then the edge."""
        self.set(clk=0, **k); await Timer(5, "ns")
        d = self.d
        o = (u(d.tick), u(d.a_o), u(d.b_o), u(d.cpush), u(d.clost)) if sample else None
        self.set(clk=1); await Timer(5, "ns")
        return o

    async def write(self, unit, addr, val):
        if not self.ready:                                    # as in the chip: every word is written once
            self.ready = True; self.set(rst_n=1)
            for a in range(4):
                for n in (0, 1): await self.write(n, a, 0)
            await self.write(2, 0, 0)
        await self.clock(False, we=1 << unit, addr=addr, wdata=val); await self.clock(False, we=0)

    async def setup(self, unit=0, P=0, T=0, Bl=0, D=None, **w2):
        self.set(rst_n=1, a_in=0, b_in=0, gone=0)
        if D is not None: await self.write(2, 0, D)
        for a, v in ((0, P), (1, T), (3, Bl), (2, word2(**w2))): await self.write(unit, a, v)

    async def zero(self, **k):
        self.set(rst_n=0, **k); await self.clock(False); await self.clock(False); self.set(rst_n=1)

    async def run(self, n, a=lambda t: 0, b=lambda t: 0):
        """n clocks with inputs a(t), b(t) = {trig, edge}. Returns the outputs of clocks 1..n, so [t] is the result of clock t."""
        out = []
        for t in range(n): out.append(await self.clock(a_in=a(t), b_in=b(t)))
        out.append(await self.clock(a_in=a(n), b_in=b(n)))
        return out[1:], [o[0] for o in out[:-1]]


def clock_family(ticks, P, T, ev=None):
    """cnt = 0..P, one per tick."""
    cnt, out = 0, []
    for tk in ticks:
        o = 0
        if tk:
            cnt = 0 if cnt >= P else cnt + 1
            o = (LEAD | EV0) * (cnt == 0) | TRAIL * (cnt == T)
        out.append(o | LEVEL * (cnt < T))
    return out


def same(got, want, what):
    for t, (g, w) in enumerate(zip(got, want)):
        assert g == w, f"{what}: clock {t}: {{ev1, ev0, level, trail, lead}} = {g:05b}, expected {w:05b}"
    assert len(got) == len(want)


@cocotb.test()
async def v50_prescaler(dut):
    """A tick every D + 1 clocks."""
    b = B(dut)
    for D in (0, 1, 2, 7, 254, 255):
        await b.setup(D=D); await b.zero(); _, tk = await b.run(3 * (D + 1) + 20)
        at = [t for t, x in enumerate(tk) if x]
        assert len(at) >= 3 and {y - x for x, y in zip(at, at[1:])} == {D + 1}, (D, at[:5])


@cocotb.test()
async def v50_rate(dut):
    """NCO: a lead at every 16-bit carry of n * P, level = bit 15; also from the prescaler."""
    b, r = B(dut), rng("rate")
    for P in (0, 1, 0x4000, 0x7FFF, 0x8000, 0xFFFF, 27307, *[r.randrange(65536) for _ in range(6)]):
        for ps in (0, 1):
            await b.setup(P=P, D=2, mode=RATE, psel=ps); await b.zero(); o, tk = await b.run(600)
            n, want = 0, []
            for x in tk:
                n += (x or not ps); carry = (x or not ps) and n * P >> 16 != (n - 1) * P >> 16
                want.append((LEAD | EV0) * bool(carry) | LEVEL * (n * P >> 15 & 1))
            same([x[1] for x in o], want, f"RATE P={P} psel={ps}")


@cocotb.test()
async def v50_clock(dut):
    """Period P + 1, trail when the count becomes T, level = cnt < T; P and T at 0, equal, and T above P. Mode 7 = 1.
    The second timer runs on the other tick source with other settings at the same time."""
    b, r = B(dut), rng("clock")
    for P, T in ((0, 0), (0, 1), (1, 0), (1, 1), (5, 0), (5, 1), (5, 5), (5, 6), (5, 0xFFFF), (99, 50), (0xFFFF, 3)):
        for m in (CLOCK, 7):
            ps, P2, T2 = r.randrange(2), r.randrange(1, 9), r.randrange(9)
            await b.setup(0, P=P, T=T, D=r.randrange(1, 4), mode=m, psel=ps); await b.setup(1, P=P2, T=T2, mode=CLOCK, psel=1 - ps)
            await b.zero(); o, tk = await b.run(400); al = [1] * 400
            same([x[1] for x in o], clock_family(tk if ps else al, P, T), f"P={P} T={T} mode={m} psel={ps}")
            same([x[2] for x in o], clock_family(al if ps else tk, P2, T2), f"timer B, P={P2} T={T2} psel={1 - ps}")


@cocotb.test()
async def v50_long_period(dut):
    """P = 0xFFFF: one lead, exactly 65,536 counts after the start."""
    b = B(dut); await b.setup(P=0xFFFF, T=0xFFFF, mode=CLOCK); await b.zero(); seen = []
    for t in range(65545):
        if t < 65530: await b.clock(False)
        else:
            o = (await b.clock())[1]
            if o & (LEAD | TRAIL): seen.append((t, o & (LEAD | TRAIL)))
    assert seen == [(65535, TRAIL), (65536, LEAD)], seen


@cocotb.test()
async def v50_resync(dut):
    """An accepted edge at every phase loads T: the next lead comes P + 1 - T ticks later. Edges in the next B ticks are
    ignored, the first one after them is taken. esel 0 to 3."""
    b = B(dut); P = 11
    for T in (0, 4, 11):
        for ps in (0, 1):
            for ph in range(0, 14 * (1 + 2 * ps)):
                await b.setup(P=P, T=T, D=2, mode=RESYNC, esel=1, psel=ps); await b.zero()
                t0 = 20 + ph; o, tk = await b.run(t0 + 60, a=lambda t: int(t >= t0))
                n, want = 0, None
                for t in range(t0 + 1, t0 + 60):
                    n += tk[t] or not ps
                    if o[t][1] & LEAD: want = n; break
                assert want == P + 1 - T, (T, ps, ph, want)
                # exact: the load gives neither trail nor lead, also for an edge before, at or after T (answer Q8)
                cnt, exp = 0, []
                for t in range(t0 + 60):
                    f = 0
                    if t == t0: cnt = T
                    elif tk[t] or not ps:
                        cnt = 0 if cnt >= P else cnt + 1; f = (LEAD | EV0) * (cnt == 0) | TRAIL * (cnt == T)
                    exp.append(f | LEVEL * (cnt < T))
                same([x[1] for x in o], exp, f"RESYNC T={T} psel={ps} phase {ph}")
    for esel in range(4):
        await b.setup(P=200, T=100, mode=RESYNC, esel=esel); await b.zero()
        o, _ = await b.run(80, a=lambda t: int(20 <= t < 50))
        got = [t for t in range(1, 80) if o[t][1] & LEVEL == 0 and o[t - 1][1] & LEVEL]
        # level = cnt < T falls when T is loaded
        assert got == {0: [], 1: [20], 2: [50], 3: [20]}[esel], (esel, got)
    for Bl in (0, 1, 2, 9, 255):
        for ps in (0, 1):
            for d in (Bl - 1, Bl, Bl + 1, Bl + 2):               # clocks (psel 0) from the accepted edge to the second one
                if d < 2: continue
                step = 1 + 2 * ps
                await b.setup(P=3000, T=1500, Bl=Bl, D=2, mode=RESYNC, esel=1, psel=ps); await b.zero()
                t0, t1 = 12, 12 + d * step
                o, tk = await b.run(t1 + 6, a=lambda t: int(t == t0 or t == t1))
                ticks = sum(tk[t] or not ps for t in range(t0 + 1, t1))     # ticks completed before the second edge
                # a second load shows as cnt = T again: read the counter itself
                taken = u(dut.a.cnt) < 1500 + sum(tk[t] or not ps for t in range(t0 + 1, t1 + 6))
                assert taken == (ticks >= Bl), (Bl, ps, d, ticks, taken)


@cocotb.test()
async def v50_gate(dut):
    """Counts only while edge = gpol; otherwise the count, and with it the phase, is frozen and no strobe comes."""
    b, r = B(dut), rng("gate")
    for gp in (0, 1):
        for ps in (0, 1):
            await b.setup(P=6, T=3, D=1, mode=GATE, gpol=gp, psel=ps); await b.zero()
            pat = []
            while len(pat) < 501: pat += [r.randrange(2)] * r.randrange(1, 15)
            o, tk = await b.run(500, a=lambda t: pat[t])
            same([x[1] for x in o], clock_family([(tk[t] or not ps) and pat[t] == gp for t in range(500)], 6, 3), f"gpol={gp} psel={ps}")


@cocotb.test()
async def v50_pulse_free(dut):
    """PULSE without oneshot: high for T counts of each P + 1; with wclk the high part counts clocks, the rest ticks."""
    b = B(dut)
    for P, T in ((9, 3), (9, 1), (4, 4), (7, 6)):
        for ps, wc in ((0, 0), (1, 0), (1, 1), (0, 1)):
            await b.setup(P=P, T=T, D=3, mode=PULSE, psel=ps, wclk=wc); await b.zero(); o, tk = await b.run(400)
            cnt, want = 0, []
            for x in tk:
                f = 0
                if x or not ps or (wc and cnt < T):
                    cnt = 0 if cnt >= P else cnt + 1; f = (LEAD | EV0) * (cnt == 0) | TRAIL * (cnt == T)
                want.append(f | LEVEL * (cnt < T))
            same([x[1] for x in o], want, f"P={P} T={T} psel={ps} wclk={wc}")


@cocotb.test()
async def v50_capture(dut):
    """cap = ticks from one accepted edge to the next, ev1 once per edge, for all esel and both tick sources."""
    b, r = B(dut), rng("cap")
    for esel in (1, 2, 3):
        for ps in (0, 1):
            await b.setup(D=2, mode=CAPTURE, esel=esel, psel=ps); await b.zero(); lv, last, tot, n = 0, None, 0, 0
            for k in range(60):
                for _ in range(r.choice([1, 2, 3, 10, 40])):
                    o = await b.clock(a_in=lv); tot += (o[0] or not ps)
                lv ^= 1; o = await b.clock(a_in=lv); tot += (o[0] or not ps)     # this clock carries the edge
                ok = esel >> (0 if lv else 1) & 1
                o2 = await b.clock(a_in=lv)
                assert (o2[1] >> 4) == ok, (esel, ps, k)
                if ok:
                    if last is not None: assert u(dut.a_cap) == tot - last, (esel, ps, k, u(dut.a_cap), tot - last)
                    last = tot; n += 1
                tot += (o2[0] or not ps)
            assert n > 20
    await b.setup(mode=CAPTURE, esel=1); await b.zero()
    for gap, want in ((65534, 65534), (65535, 65535), (65536, 65535), (66500, 65535)):
        await b.clock(False, a_in=1)
        for _ in range(gap - 1): await b.clock(False, a_in=0)
        await b.clock(False, a_in=1); await b.clock(False, a_in=0); got = u(dut.a_cap)
        assert got == want, f"{gap} ticks between the edges: {got}"
        await b.zero()


@cocotb.test()
async def v50_capture_push(dut):
    """cpush: two entries, low byte tag 0, then high byte tag 1, held until gone. A capture before both are gone is
    reported lost, does not change cap, still fires ev1 and restarts the count. cpush = 0: cap always follows, no entry.
    Before the start (cap_en = 0) nothing is pushed."""
    b, r = B(dut), rng("cpush"); lost = kept = 0
    for cp, en in ((1, 1), (0, 1), (1, 0)):
        await b.setup(mode=CAPTURE, esel=1, cpush=cp); await b.zero(cap_en=en)
        cap = since = pend = 0
        pattern = [r.choice([2, 3, 5, 8, 30, 300, 700]) for _ in range(260)]; edges = set(); t = 5
        for g in pattern: edges.add(t); t += g
        for t in range(min(t, 20000)):
            gone = int(pend and r.random() < .06); e = t in edges
            o = await b.clock(a_in=int(e), gone=gone); since += 1
            assert (o[3] & 1) == bool(pend), (cp, en, t, "entry waiting", o[3], pend)
            if e:
                free = pend == 0 or (pend == 1 and gone)
                assert (o[4] & 1) == int(cp and not free), (cp, en, t, "lost flag")
                if free or not cp:
                    cap = min(since, 65535); kept += 1
                else: lost += 1
                since = 0
            if gone: pend -= 1
            if e and cp and en and free: pend = 2
            assert u(dut.a_cap) == cap, (cp, en, t, u(dut.a_cap), cap)
            if pend: assert u(dut.a_ent) == (cap & 255 if pend == 2 else 0x100 | cap >> 8), (t, hex(u(dut.a_ent)), cap)
    assert lost > 20 and kept > 60, (lost, kept)


@cocotb.test()
async def v50_timeout(dut):
    """Not armed after a reset. Armed by an accepted edge: ev1 once, P counts later; level = armed and not expired.
    An edge before the end restarts the count, one after the end arms it again. A steady line never repeats ev1."""
    b = B(dut)
    for P in (1, 2, 20, 300):
        for ps in (0, 1):
            await b.setup(P=P, D=2, mode=TIMEOUT, esel=1, psel=ps); await b.zero()
            n = (P + 6) * (1 + 2 * ps); e = [30, 30 + n // 2 if P > 5 else 30 + 3 * n, 30 + 4 * n]
            o, tk = await b.run(30 + 6 * n, a=lambda t: int(t in e)); cnt, on, want = 0, 0, []
            for t in range(30 + 6 * n):
                f = 0
                if t in e: cnt, on = 0, 1
                elif on and (tk[t] or not ps):
                    cnt += 1
                    if cnt == P: on, f = 0, EV1
                want.append(f | LEVEL * on)
            same([x[1] for x in o], want, f"TIMEOUT P={P} psel={ps}")
            assert sum(bool(x[1] & EV1) for x in o) in (2, 3)


def visible(o, bit): return [t for t, x in enumerate(o) if x[1] & bit]


@cocotb.test()
async def v104_oneshot(dut):
    """R-TIM-2: a one-shot pulse is high for exactly T counts; one period per rising edge of trig, then quiet."""
    b = B(dut); bad = []
    for ps, wc in ((0, 0), (1, 0), (1, 1)):
        for T in (1, 2, 5):
            for ph in range(4 if ps else 1):
                await b.setup(P=8, T=T, D=3, mode=PULSE, oneshot=1, psel=ps, wclk=wc); await b.zero()
                t0 = 20 + ph; o, tk = await b.run(120, a=lambda t: 2 * int(t0 <= t < t0 + 70))
                hi = visible(o, LEVEL); n = sum(tk[t] or not ps or wc for t in range(t0 + 1, 120) if hi and t <= hi[-1] + 1)
                ld = visible(o, LEAD)
                if not (hi and hi[0] == t0 and hi == list(range(hi[0], hi[-1] + 1)) and n == T and len(ld) == 1):
                    bad.append(f"psel={ps} wclk={wc} T={T}: high for {n} counts, leads {len(ld)}")
    dut._log.info(f"RESULT {len(bad)} deviations; first {bad[:3]}"); assert not bad


async def restart(dut, tmode):
    b = B(dut); bad = []; P = 9
    for mode in (CLOCK, RESYNC, GATE, PULSE, TIMEOUT, RATE):
        for ps in (0, 1):
            for ph in range(12):
                inc = 0x3000 if mode == RATE else P
                await b.setup(P=inc, T=4, D=2, mode=mode, psel=ps, tmode=tmode); await b.zero()
                t0 = 30 + ph; hold = 25                       # tmode 1: high for 25 clocks, the restart is the fall
                o, tk = await b.run(t0 + 90, a=lambda t: 2 * int(t0 - hold <= t < t0) if tmode else 2 * int(t >= t0))
                cnt = lambda t: sum(tk[x] or not ps for x in range(t0 + 1, t + 1))
                bit, need = (EV1, P) if mode == TIMEOUT else (LEAD, 6 if mode == RATE else P + 1)
                f = [t for t in visible(o, bit) if t >= t0]
                if not f or cnt(f[0]) != need: bad.append(f"mode {mode} psel={ps}: {'lead' if bit == LEAD else 'ev1'} after {cnt(f[0]) if f else None} counts, not {need}")
                if o[t0][1] & (LEAD | TRAIL): bad.append(f"mode {mode} psel={ps}: strobe from the restart clock")
                if tmode and any(o[t][1] for t in range(t0 - hold, t0)): bad.append(f"mode {mode}: output while held")
    dut._log.info(f"RESULT {len(bad)} deviations in {12 * 12} cases; first {bad[:3]}"); assert not bad


@cocotb.test()
async def v104_restart_edge(dut): await restart(dut, 0)


@cocotb.test()
async def v104_restart_hold(dut): await restart(dut, 1)


@cocotb.test()
async def v50_write_restarts(dut):
    """A write to word 2 restarts a running timer: count to 0, a one-shot stops, a time-out is disarmed."""
    b = B(dut)
    for ph in range(12):
        await b.setup(P=11, T=6, mode=CLOCK); await b.zero(); await b.run(15 + ph)
        await b.write(0, 2, word2(mode=CLOCK)); await b.clock(); o, _ = await b.run(30); f = visible(o, LEAD)
        assert f and f[0] == visible((await phase0(b))[0], LEAD)[0], (ph, f)
    await b.setup(P=50, T=40, mode=PULSE, oneshot=1); await b.zero(); o, _ = await b.run(10, a=lambda t: 2 * int(t == 3))
    assert o[9][1] & LEVEL; await b.write(0, 2, word2(mode=PULSE, oneshot=1)); o, _ = await b.run(80); assert not any(x[1] for x in o)
    await b.setup(P=30, mode=TIMEOUT, esel=1); await b.zero(); o, _ = await b.run(10, a=lambda t: int(t == 3))
    assert o[9][1] & LEVEL; await b.write(0, 2, word2(mode=TIMEOUT, esel=1)); o, _ = await b.run(80); assert not any(x[1] for x in o)


async def phase0(b):
    await b.zero(); await b.write(0, 2, word2(mode=CLOCK)); await b.clock(); return await b.run(30)


@cocotb.test()
async def lockstep_timer(dut):
    """Random settings and inputs against the model. A capture edge in a restart clock may give any value (V-104)."""
    b, r = B(dut), rng("ls"); n = 0
    for k in range(int(os.environ.get("CASES", 250))):
        P, T, Bl, D = r.choice([r.randrange(12), r.randrange(65536)]), r.choice([r.randrange(12), r.randrange(65536)]), r.choice([0, r.randrange(20)]), r.randrange(4)
        w = r.getrandbits(11) & ~(1 << 10 if r.random() < .5 else 0)
        if r.random() < .5: w &= ~(3 << 8)
        b.set(rst_n=1, a_in=0, gone=0); await b.write(2, 0, D)
        for a, v in ((0, P), (1, T), (3, Bl), (2, w)): await b.write(0, a, v)
        await b.zero(); m = Model("t", has_cap=True); q = Prescaler()
        for a, v in ((0, P), (1, T), (3, Bl), (2, w)): m.cfg(a, v)
        q.w[0] = D; q.reset(); m.reset(); pe, pt = r.choice([.02, .1, .5]), r.choice([0, .01, .1]); e = tr = 0; ig = False
        for t in range(300):
            if r.random() < pe: e ^= 1
            if r.random() < pt: tr ^= 1
            gone = int(bool(m.cap_push) and r.random() < .2)
            o = await b.clock(a_in=tr << 1 | e, gone=gone); n += 1
            want = m.ev1 << 4 | m.ev0 << 3 | m.level << 2 | m.trail << 1 | m.lead
            assert o[0] == q.tick and o[1] == want, f"case {k} clock {t}: P={P} T={T} B={Bl} D={D} w2={w:03x}: {o[1]:05b}, model {want:05b}"
            cp0 = len(m.cap_push); go = (tr and not m.pt) if not w >> 8 & 1 else (m.pt and not tr)
            if gone and cp0 == 1: m.cap_push.pop(0)
            held = bool(w >> 10 & 1 and m.cap_push)              # a capture now is dropped: cap stays
            m.clock(e, tr, q.tick); q.clock()
            if gone and cp0 == 2: m.cap_push.pop(0)
            if w & 7 == CAPTURE and m.ev1 and not held: ig = bool(go)      # stored: from a restart clock (free) or not
            if not ig: assert u(dut.a_cap) == m.cap, f"case {k} clock {t}: cap {u(dut.a_cap)}, model {m.cap}, w2={w:03x}"
            assert u(dut.cpush) & 1 == bool(m.cap_push), f"case {k} clock {t}: entry waiting"
    dut._log.info(f"RESULT {n} clocks compared")
