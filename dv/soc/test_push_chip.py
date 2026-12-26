"""Push hand-shake with the real producers at chip level (R-PUSH, R-OP-1, R-OP-2): V-35, V-36, V-43, V-44, V-103.
The expected order and the lost entries follow the pool datasheet 1.7, table of producers."""
import cocotb
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, RisingEdge
from tfp_lib import u
from host import CLR, GUARD, HALT, PINS, RB, RUN, SRST, Host, rng

# SerDes k: RX, input = ui_in[3], one bit per clock (prescaler tick, period 1). T0, T1: CAPTURE, both edges of ui_in[3]
SEL = sum(1 << 3 * (5 * k + 1) for k in range(4))
BASE = {0xA60: 0, 0xA00: 0xFFFF, 0xA10: 0xFFFF, 0xA02: 5 | 3 << 3 | 1 << 10, 0xA12: 5 | 3 << 3 | 1 << 10, **{0x8C8 + i: SEL >> 16 * i & 0xFFFF for i in range(4)}}


class Ref:
    """One held entry per producer. Stored when granted and no TIA entry is in front; dropped on a full FIFO;
    a new entry that meets a held one is lost."""

    def __init__(self, top):
        self.d, self.want, self.got = top.dut, {f: [] for f in range(12)}, {f: [] for f in range(12)}
        self.pend, self.flags, self.lost_held, self.lost_full, self.made, self.bad = {}, 0, 0, 0, 0, []; self.cap_held = 0
        self.top, self.read = top, 0; self.ops_10_11 = 0
        self.last = {}; self.since, self.longest, self.n = {}, [0] * 12, 0; self.lost_tia = 0      # clocks an operator entry waits
        self.new, self.early = hasattr(self.d.g_s[0].u, "u_hold"), False       # rewritten timer and SerDes

    async def run(self):
        d = self.d
        while True:
            await RisingEdge(self.top.clk)                 # values just before the edge
            pr, full, fp, em, pop, st = (u(x) for x in (d.q_pr, d.q_full, d.f_push, d.q_empty, d.q_pop, d.started))
            fd = str(d.f_din.value) if fp else ""; new = u(d.f_lost); self.lost_tia += new.bit_count()   # two rules clash: proven in formal/fabric_props.v
            if u(d.q_drop) != self.flags and len(self.bad) < 5: self.bad.append(f"drop flags {u(d.q_drop):03x}, expected {self.flags:03x}")
            self.ops_10_11 |= u(d.q_push) & ~fp & 0xC00
            if pop & ~em:
                do = str(d.q_dout.value)
                for f in range(12):
                    if pop >> f & 1 and not em >> f & 1: self.got[f].append(int(do[143 - (12 * f + 11): 144 - 12 * f], 2))
            come = {}
            for k, x in self.last.items():                 # read-back 0x926, 0x927: the last received entry; a lost one changes nothing
                w = d.rd_words.value[64 * 6 + 32 * k + 31:64 * 6 + 32 * k]
                if str(w) != f"{x:032b}" and len(self.bad) < 5: self.bad.append(f"read-back of S{k}: {w}, expected {x:03x}")
            if self.new:
                for k in range(4):
                    s = d.g_s[k].u.u_hold
                    if u(s.in_v): come[k] = [u(s.d)]; self.early |= not st
                for k in range(2):                         # two entries: low byte tag 0, high byte tag 1
                    t = d.g_t[k].u
                    if u(t.g_cap.take) and st: c = u(t.csat); come[8 + k] = [c & 0xFF, 1 << 8 | c >> 8]
            else:
                rxv = u(d.s_rxv)
                for k in range(4):
                    if rxv >> k & 1 and st: come[k] = [u(d.g_s[k].u.rx_word) & 0xFFF]
                for k in range(2):
                    if u(d.g_t[k].u.g_full.capt) and st: come[8 + k] = [u(d.g_t[k].u.cnt) & 0xFFF]
            self.n += 1
            for f in range(12):
                if fp >> f & 1:
                    if pr >> f & 1: self.want[f].append(int(fd[143 - (12 * f + 11): 144 - 12 * f], 2))
                    elif full >> f & 1: new |= 1 << f; self.lost_full += 1
                elif f in self.pend:
                    if pr >> f & 1: self.want[f].append(self.pend[f].pop(0))
                    elif full >> f & 1: self.pend[f].pop(0); new |= 1 << f; self.lost_full += 1
                    if not self.pend[f]: del self.pend[f]
                    if pr >> f & 1 or full >> f & 1: self.longest[f] = max(self.longest[f], self.n - self.since[f] - 1)
                if f in come:
                    self.made += 1
                    if f in self.pend: new |= 1 << f; self.lost_held += 1; self.cap_held += f >= 8
                    else:
                        self.pend[f] = come[f]; self.since[f] = self.n
                        if self.new and f < 4: self.last[f] = come[f][0]
            self.flags = (0 if u(d.ovf_clr) else self.flags) | new
            if not u(d.rst_n_s): self.pend, self.flags = {}, 0

    async def reader(self):
        while True:
            await FallingEdge(self.top.clk)
            self.d.q_pop.value = Force(self.read & ~u(self.d.q_empty) & 0xFFF)


@cocotb.test()
async def v35_operators_and_tia(top):
    """All four SerDes, both captures and two rules push FIFOs 0-3, 8, 9 as fast as they can."""
    r = rng("v35c"); tot = [0, 0, 0, 0]
    for ln in (0, 1, 4, 11):                                # SerDes word length - 1
        h = Host(top, 15.0); d = h.d; a, b = r.choice([(0, 8), (2, 9), (8, 3)])
        await h.load(f".slot 0 prio=1 start=A\n.state A\n  when TRUE -> add r1, #1 ; push {a}\n.slot 1 prio=1 start=A\n.state A\n  when TRUE -> add r1, #1 ; push {b}",
                     {**BASE, **{0xA70 + 16 * k: ln for k in range(4)}}, start=False, backdoor=True)
        for s in (0, 1): d.u_t.g_act.u_act.g_full.u_rf.g_s[s].g_r[1].q.value = 0
        ref = Ref(top); jobs = [cocotb.start_soon(ref.run()), cocotb.start_soon(ref.reader())]
        async def toggle():
            while True:                                      # bursts of an edge per clock: captures meet held ones
                gap = r.choice([[1], [1, 2, 3], [1, 2, 5], [2, 30]])     # unequal: a wrong capture value shows
                for _ in range(r.randrange(2, 30)): await h.clocks(r.choice(gap)); h.pins ^= 1; h.drive()
        jobs.append(cocotb.start_soon(toggle()))
        ref.read = 0xFFF; await h.ctrl(GUARD | PINS | RUN); await h.clocks(700)
        ref.read = r.getrandbits(12); await h.clocks(700); ref.read = 0xFFF; await h.clocks(400)
        jobs[2].cancel()
        for f in range(12):
            n = len(ref.got[f]); assert ref.got[f] == ref.want[f][:n] and len(ref.want[f]) - n < 70, (ln, f, ref.got[f][:9], ref.want[f][:9])
        assert not ref.bad and not ref.early, (ln, ref.bad)
        tot = [x + y for x, y in zip(tot, (ref.made, ref.lost_held, ref.lost_full, ref.cap_held))]
        for j in jobs[:2]: j.cancel()
        d.q_pop.value = Release(); await h.clocks(1)
    top._log.info(f"RESULT {tot[0]} operator entries, {tot[1]} met a held one ({tot[3]} of them captures), {tot[2]} lost on a full FIFO (operators and TIA); the rest in order")
    assert tot[0] > 2000 and tot[1] > 100 and tot[2] > 100 and tot[3] > 20


@cocotb.test()
async def v36_drop_flags_read_back(top):
    """S1 (8-bit words) fills FIFO 1, nothing reads it: only bit 37 of 0x922 rises. It stays while there is room again,
    CTRL bit 3 clears it. Host pushes to a full FIFO set no drop flag."""
    h = Host(top, 15.0); d = h.d
    sel = 1 << 18                                           # SerDes 1 tick = prescaler tick; the others stand still
    await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop",
                 {0xA60: 15, 0xA80: 7, 0x8C8: sel & 0xFFFF, 0x8C9: sel >> 16, 0xA10: 0}, backdoor=True)
    rb = lambda: h.read(RB + 2)
    assert await rb() >> 36 == 0
    await h.clocks(128 * 70); w = await rb(); assert w >> 36 == 2 and w >> 12 & 0xFFF == 2, hex(w)
    await h.pop(1, 8); w = await rb(); assert w >> 36 == 2, "sticky"
    for _ in range(3): await h.pop(1, 40)
    await h.ctrl(GUARD | PINS | RUN | CLR); await h.ctrl(GUARD | PINS | RUN); w = await rb()
    assert w >> 36 == 0, hex(w)
    await h.push(2, 0, list(range(67))); w = await rb(); assert w >> 36 & ~2 == 0 and w >> 12 & 0xFFF & ~2 == 1 << 6, hex(w)


@cocotb.test()
async def v35_operator_behind_rules(top):
    """2, 3 and 4 slots push the FIFO of a receiving SerDes as fast as they can (architect file 24). `Ref` checks order, losses
    and drop flags in every clock. Pool datasheet 1.7: the wait of the SerDes entry has no fixed bound."""
    out = {}
    for busy in (0, 1):                                      # 1: the other SerDes and the captures use the pool as well
        for slots in (2, 3, 4):
            h = Host(top, 15.0); d = h.d; cfg = {**BASE, **{0xA70 + 16 * k: 7 for k in range(4)}}
            if not busy: cfg.update({0x8C8: 1 << 3, 0x8C9: 0, 0x8CA: 0, 0x8CB: 0, 0xA02: 0, 0xA12: 0})
            await h.load("\n".join(f".slot {s} prio=1 start=A\n.state A\n  when TRUE -> push 0, #{s + 1}, tag=0" for s in range(slots)), cfg, start=False, backdoor=True, profile="spec")
            ref = Ref(top); jobs = [cocotb.start_soon(ref.run()), cocotb.start_soon(ref.reader())]; ref.read = 0xFFF
            async def toggle():
                while True: await h.clocks(rng.r.randrange(1, 6)); h.pins ^= 1; h.drive()
            rng.r = rng(f"v35s{slots}{busy}"); jobs.append(cocotb.start_soon(toggle()))
            await h.ctrl(GUARD | PINS | RUN); await h.clocks(1500)
            f0 = ref.want[0]; assert ref.got[0] == f0[:len(ref.got[0])] and len(f0) - len(ref.got[0]) < 70 and not ref.bad, (busy, slots, ref.bad)
            out[busy, slots] = dict(stored=len(f0), lost_rules=ref.lost_tia, lost_serdes=ref.lost_held, full=ref.lost_full, wait=max(ref.longest[0], ref.n - ref.since[0] if 0 in ref.pend else 0), flag=ref.flags & 1)
            if ref.lost_held or ref.lost_tia: assert ref.flags
            for j in jobs: j.cancel()
            d.q_pop.value = Release(); await h.clocks(1)
    top._log.info("RESULT " + "; ".join(f"{'busy' if b else 'free'} pool, {s} slots: {v}" for (b, s), v in out.items()))


@cocotb.test()
async def v43_matchers_do_not_push(top):
    """The matchers fire events and no operator writes FIFOs 10 and 11; a rule can."""
    h = Host(top, 15.0); d = h.d; seen = 0
    await h.load(".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> nop\n  when ev:pm0.ev -> push 10, #1, tag=0 -> B\n.state B\n  when TRUE -> push 11, #2, tag=0 -> C\n.state C\n  when f7 -> nop",
                 {**BASE, 0xA70: 7, 0xB30: 1, 0xB32: 1}, start=False, backdoor=True, profile="spec")     # strobe: bits of SerDes 0
    ref = Ref(top); j = cocotb.start_soon(ref.run()); await h.ctrl(GUARD | PINS | RUN)
    for _ in range(600):
        await FallingEdge(top.clk); seen |= u(d.pm_ev)
        h.pins ^= 1; h.drive()
    j.cancel()
    n = [u(d.u_pool.g_fifo[f].wr) for f in (10, 11)]
    top._log.info(f"RESULT matcher events seen {seen:03b}, entries in FIFOs 10, 11: {n}")
    assert seen & 1 and n == [1, 1] and not ref.ops_10_11


@cocotb.test()
async def v44_glue_ring(top):
    """Six cells as a ring: the pin enters at any cell, every next cell passes its neighbour on, one clock per cell."""
    h = Host(top, 15.0); d = h.d; r = rng("v44")
    for s in range(6):
        cfg = {0xAF0 + 2 * c: 0xAAAA if c == s else 0xCCCC for c in range(6)}      # LUT = i0 or i1
        await h.load(None, cfg, start=False, backdoor=True); await h.clocks(12); hist = []
        for t in range(80):
            await FallingEdge(top.clk); hist.append(u(d.g_so))
            if r.random() < .4: h.pins ^= 1; h.drive()
        for k in range(1, 6):
            c = (s + k) % 6
            assert all(hist[t] >> c & 1 == hist[t - k] >> s & 1 for t in range(k, 80)), (s, c)
        assert len({x >> s & 1 for x in hist}) == 2


@cocotb.test()
async def v103_chip_halt(top):
    """Global and slot halt through CTRL while a rule pushes all the time into a busy pool: once the slot has
    acknowledged, no entry of it is on the way, and the status word says so."""
    r = rng("v103"); h = Host(top, 15.0); d = h.d
    await h.load(".slot 0 prio=1 start=A\n.state A\n  when TRUE -> add r1, #1 ; push 0\n.slot 1 prio=1 start=A\n.state A\n  when TRUE -> add r1, #1 ; push 8",
                 {**BASE, **{0xA70 + 16 * k: 0 for k in range(4)}}, backdoor=True)
    ref = Ref(top); ref.read = 0xFFF; js = [cocotb.start_soon(ref.reader())]; bad = []; n = [0]
    async def watch():
        old = 0
        while True:
            await RisingEdge(top.clk)
            a = u(d.t_hack); busy = (u(d.f_push) & 1) | (u(d.f_push) >> 8 & 1) << 1
            n[0] += bin(a & ~old & 3).count("1")
            if a & busy & 3: bad.append((a, busy))
            old = a
    js.append(cocotb.start_soon(watch()))
    for _ in range(30):
        bits = r.choice([HALT, 1 << 4, 1 << 5, 3 << 4])
        await h.ctrl(GUARD | PINS | RUN | bits); await h.clocks(30)
        q = await h.read(RB); want = 3 if bits == HALT else bits >> 4
        assert q >> 17 & 1 and u(d.t_hack) & want == want, (hex(bits), hex(q))
        await h.ctrl(GUARD | PINS | RUN); await h.clocks(r.randrange(20, 60))
    for j in js: j.cancel()
    d.q_pop.value = Release()
    assert not bad and n[0] >= 30, (bad[:3], n)
