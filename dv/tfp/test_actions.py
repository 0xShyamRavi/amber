"""New TIA actions and head-arrival events (R-ISA, R-HA): V-10 to V-13, V-20 to V-24 of Arch_input_DV
file 01. Expected values come from the TIA datasheet v0.8 (4.3, 5.1) and the pool datasheet v0.5 (2.x).
Needs RTL with these features (runner.features: TIA2)."""
import os, random
import cocotb
from tfp_lib import Bench, model_image, u
from test_directed import NAMES, Run, S0

SEED = int(os.environ.get("SEED", 1))
HA = "".join(f".sig q{f}.ha = {35 + f} event\n" for f in range(12))


class Act(Run):
    async def go(self, src, start=True):
        await self.reset()
        img = model_image(HA + src, "spec")
        await self.load_image(img); await self.flush(); await self.init_regs(0)
        self.clear()
        for _ in range(4): await self.step()
        if start: await self.step(start=1)

    def clear(self):
        self.fires, self.pushes, self.pops, self.cmds, self.wait = [], [], [], [], {}
        self.rewinds = []

    def probe(self):
        d = self.dut
        p, q, c = u(d.o_fpush), u(d.o_fpop), u(d.o_cmd)
        self.ready, self.empty = u(d.o_push_ready), u(d.o_empty)
        dout = str(d.o_dout.value)
        def head(f): return int(dout[143 - (12 * f + 11): 144 - 12 * f], 2)
        if p:
            din = str(d.o_fdin.value)
            self.pushes += [(self.t, f, int(din[143 - (12 * f + 11): 144 - 12 * f], 2)) for f in range(12) if p >> f & 1]
        x = q | self._d.get("x_pop", 0)
        self.pops += [(self.t, f, head(f)) for f in range(12) if x >> f & 1 and not self.empty >> f & 1]
        if c: self.cmds.append((self.t, c))
        if u(d.q_rewind): self.rewinds.append(self.t)

    async def feed(self, f, entries, gap=lambda: 0, commit=True, **kw):
        """Host-like producer: holds each entry until it is stored; FIFOs 0-3 commit every entry."""
        for e in entries:
            while True:
                await self.step(x_push=1 << f, x_din=e << 12 * f, **kw)
                if self.ready >> f & 1: break
            if f < 4 and commit: await self.step(x_wc=1 << f)
            await self.idle(gap())


@cocotb.test()
async def v10_pop_push_move(dut):
    """Every slot and FIFO: pop, both push forms, move with both tag forms. Fire to pool strobe: 2 clocks."""
    b, r = Act(dut), random.Random(f"{SEED}.v10")
    for f in range(12):
        s, g, h = (f + SEED) % 4, (f + 5) % 12, (f + 7) % 12
        for s in range(4):
            t1, t2, v, t3 = r.randrange(16), r.randrange(8), r.randrange(256), r.randrange(16)
            ev, d = f"when ev:{NAMES[s]} ->", r.randrange(8)
            await b.go(f".slot {s} prio=1 start=A\n.state A\n  {ev} pop r{d}, {f} -> B\n.state B\n  {ev} push {g}, r{d}, tag={t1} -> C\n"
                       f".state C\n  {ev} push {g}, #{v}, tag={t2} -> D\n.state D\n  {ev} move {h}, {f}, tag=keep -> E\n"
                       f".state E\n  {ev} move {h}, {f}, tag={t3} -> F\n.state F\n  when f7 -> nop")
            e = [r.randrange(4096) for _ in range(3)]
            await b.feed(f, e); await b.idle(20)
            b.clear()
            for _ in range(5): await b.step(op_ev=1 << S0[s]); await b.idle(24)
            t = [x[0] for x in b.fires]; assert len(t) == 5, t
            assert b.pops == [(t[0] + 2, f, e[0]), (t[3] + 2, f, e[1]), (t[4] + 2, f, e[2])], (s, f, t, b.pops)
            want = [(t[1] + 2, g, t1 << 8 | e[0] & 255), (t[2] + 2, g, t2 << 8 | v), (t[3] + 2, h, e[1]), (t[4] + 2, h, t3 << 8 | e[2] & 255)]
            assert b.pushes == want, (s, f, t, b.pushes, want)
            regs = u(dut.o_regs) >> 64 * s & (1 << 64) - 1
            assert regs == (e[0] & 255) << 8 * d, "only the popped register may change"


@cocotb.test()
async def v10_cmd_pin(dut):
    """Every command line and pin action from action A, one clock after the fire; no register changes."""
    b = Act(dut)
    acts = [(f"cmd {n}", 1 << n) for n in range(32)] + [(f"pin {p}, {v}", 1 << (p if v else 15 + p)) for p in range(15) for v in (0, 1)]
    for i in range(0, len(acts), 8):
        part = acts[i:i + 8]; s = i // 8 % 4
        await b.go(f".slot {s} prio=1 start=S0\n" + "\n".join(f".state S{k}\n  when ev:{NAMES[s]} -> {a} -> S{(k + 1) % 8}" for k, (a, _) in enumerate(part)
                   ) + "".join(f"\n.state S{k}\n  when f7 -> nop" for k in range(len(part), 8)))
        b.clear()
        for _ in part: await b.step(op_ev=1 << S0[s]); await b.idle(9)
        assert b.cmds == [(f[0] + 1, m) for f, (_, m) in zip(b.fires, part)] and len(b.cmds) == len(part), (part, b.cmds)
        assert u(dut.o_regs) == 0 and not b.pushes and not b.pops


@cocotb.test()
async def v11_four_pops_together(dut):
    b, r = Act(dut), random.Random(f"{SEED}.v11")
    for _ in range(10):
        fs = r.sample(range(12), 4)
        await b.go("\n".join(f".slot {s} prio=1 start=A\n.state A\n  when ev:{NAMES[s]} -> pop r{s}, {f}" for s, f in enumerate(fs)))
        e = [r.randrange(4096) for _ in fs]
        for f, x in zip(fs, e): await b.feed(f, [x])
        await b.idle(15); b.clear(); await b.step(op_ev=sum(1 << x for x in S0)); await b.idle(8)
        assert len({x[0] for x in b.fires}) == 1 and len(b.fires) == 4
        assert sorted(b.pops) == sorted((b.fires[0][0] + 2, f, x) for f, x in zip(fs, e))
        for s, x in enumerate(e): assert u(dut.o_regs) >> 72 * s & 255 == x & 255


@cocotb.test()
async def v12_pop_with_side_push(dut):
    b, r = Act(dut), random.Random(f"{SEED}.v12")
    for f in range(12):
        s, g = f % 4, (f + 1 + r.randrange(11)) % 12
        await b.go(f".slot {s} prio=1 start=A\n.state A\n  when ev:q{f}.ha -> pop r6, {f} ; push {g}")
        e = r.randrange(4096); await b.feed(f, [e]); await b.idle(20)
        assert [x[1:] for x in b.pushes] == [(g, s << 8 | e & 255)] and u(dut.o_regs) >> 64 * s + 48 & 255 == e & 255


@cocotb.test()
async def v13_transactions(dut):
    """TIA commit, drop, release, rewind on FIFOs 0-3; with host strobes in the same clock; drop beats commit;
    release does not cover the entry popped by the same rule."""
    b = Act(dut); ptr = lambda f, k: u(dut.o_ptr) >> (33 * f + 11 * k) & 0x7F       # 0 write, 1 read, 2 release
    for f in range(4):
        n0 = NAMES[0]
        async def rule(act, **host):                        # host strobe in the clock of the TIA strobe
            await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:{n0} -> {act} -> B\n.state B\n  when f7 -> nop")
            await b.feed(f, [1, 2, 3], commit=False); await b.idle(12)
        async def fire(**host):
            await b.step(op_ev=1); await b.idle(3); await b.step(**host); await b.idle(12)
        other = 1 << (f + 1) % 4
        await rule(f"commit {f}"); assert u(dut.o_empty) >> f & 1; await fire(); assert not u(dut.o_empty) >> f & 1
        await rule(f"drop {f}"); await fire(); assert ptr(f, 0) == 0 and u(dut.o_empty) >> f & 1
        await rule(f"commit {f}"); await fire(x_wd=1 << f); assert ptr(f, 0) == 0 and u(dut.o_empty) >> f & 1, "host drop, TIA commit"
        await rule(f"drop {f}"); await fire(x_wc=1 << f); assert ptr(f, 0) == 0 and u(dut.o_empty) >> f & 1, "host commit, TIA drop"
        await rule(f"commit {f}"); await b.feed((f + 1) % 4, [9], commit=False); await fire(x_wc=other)
        assert not u(dut.o_empty) >> f & 1 and not u(dut.o_empty) >> (f + 1) % 4 & 1, "commits of two FIFOs in one clock"
        await rule(f"release {f} ; pop {f}"); await b.step(x_wc=1 << f); await b.idle(12)
        await b.step(x_pop=1 << f); await b.idle(8); await fire()
        assert (ptr(f, 1) >= 2, ptr(f, 2)) == (True, 1), ("release with a pop", ptr(f, 1), ptr(f, 2))
        await rule(f"rewind {f}"); await b.step(x_wc=1 << f); await b.idle(12)
        for _ in range(2): await b.step(x_pop=1 << f); await b.idle(8)
        await fire(); b.clear()
        for _ in range(3): await b.step(x_pop=1 << f); await b.idle(8)
        assert [x[2] for x in b.pops] == [1, 2, 3]


@cocotb.test()
async def v20_one_fire_per_entry(dut):
    """1 to 64 entries, random gaps, pool idle or loaded by the other FIFOs: one fire and one pop each."""
    b, r = Act(dut), random.Random(f"{SEED}.v20")
    for f in range(12):
        load = f % 2; n = r.choice([1, 2, 5, 40, 64]); s = r.randrange(4)
        await b.go(f".slot {s} prio=1 start=A\n.state A\n  when ev:q{f}.ha -> pop r0, {f}")
        e = [r.randrange(4096) for _ in range(n)]; mask = 0xFFF & ~(1 << f) if load else 0
        base = b.step
        async def busy(**kw):                                 # other FIFOs pushed and popped all the time
            kw["x_push"] = kw.get("x_push", 0) | r.getrandbits(12) & mask
            kw["x_pop"] = kw.get("x_pop", 0) | r.getrandbits(12) & r.getrandbits(12) & mask
            await base(**kw)
        b.step = busy
        await b.feed(f, e, gap=lambda: r.choice([0, 0, 1, 2, 3, 5, 20]))
        for _ in range(60): await b.step()
        b.step = base
        assert len(b.fires) == n and [x[2] for x in b.pops if x[1] == f] == e, (f, n, load, len(b.fires))
        assert not u(dut.o_ovf)


@cocotb.test()
async def v22_waiting_entry(dut):
    """An entry at the head before the start is reported once; drained before the start: no event."""
    b = Act(dut)
    for f in range(12):
        for drained in (0, 1):
            for gap in range(8):
                await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:q{f}.ha -> nop", start=False)
                await b.feed(f, [0x123]); await b.idle(10 if drained else gap)
                if drained: await b.step(x_pop=1 << f); await b.idle(gap)
                await b.step(start=1); await b.idle(25)
                assert len(b.fires) == 1 - drained and not u(dut.o_ovf), (f, drained, gap, b.fires)


async def rewind_sweep(dut, fifos, halted):
    """Rewind of a 4-entry packet at clock offset `off` after its commit. R-HA-5: after the rewind the packet is
    read again in full and in order, with exactly one fire per entry; no fire comes from the old head."""
    b = Act(dut); e = [0x111, 0x222, 0x333, 0x444]; seen, bad = set(), []
    for f in fifos:
        for tia in (0, 1):
            for off in range(0, 32):
                src = f".slot 0 prio=1 start=A\n.state A\n  when ev:q{f}.ha -> pop r0, {f}\n"
                if tia: src += f".slot 1 prio=1 start=A\n.state A\n  when ev:t1.ev0 -> rewind {f} -> B\n.state B\n  when f7 -> nop"
                await b.go(src); await b.feed(f, e, commit=False); await b.idle(6); b.clear()
                await b.step(x_wc=1 << f)
                for k in range(80):
                    kw = ({"op_ev": 1 << S0[1]} if tia else {"x_rw": 1 << f}) if k == off else {}
                    # halted: slot 0 stops a little before the rewind, so that an old event is still latched
                    await b.step(halt_req=int(halted and off - 3 <= k < off + 12), **kw)
                await b.idle(40); t = b.rewinds; assert len(t) == 1
                got = [x[2] for x in b.pops]; n = len(got) - 4; seen.add(n)
                after = sum(x[0] > t[0] for x in b.fires)
                if not 0 <= n <= 4 or got != e[:n] + e or after != 4 or u(dut.o_ovf):
                    bad.append((f, "TIA" if tia else "host", off, f"{len(got)} entries read, {after} fires after the rewind"))
    dut._log.info(f"RESULT entries popped before the rewind: {sorted(seen)}; {len(bad)} deviations, first {bad[:3]}")
    assert not bad and len(seen) >= (3 if halted else 5)


@cocotb.test()
async def v23_rewind_fifo_0_1(dut):
    await rewind_sweep(dut, (0, 1), False)


@cocotb.test()
async def v23_rewind_fifo_2_3(dut):
    await rewind_sweep(dut, (2, 3), False)


@cocotb.test()
async def v23_rewind_halted(dut):
    """The reading slot is halted around the rewind: its latched event must be forgotten."""
    await rewind_sweep(dut, (SEED % 4,), True)


@cocotb.test()
async def v24_mixed_modes(dut):
    """One FIFO latched, its neighbour level."""
    b = Act(dut)
    for f in range(11):
        await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:q{f}.ha -> nop\n.slot 1 prio=1 start=A\n.state A\n  when lv:q{f + 1}.ne, ev:t0.ev0 -> nop")
        q = lambda k: u(dut.o_evq) >> 35 + k & 1
        await b.feed(f, [1]); await b.feed(f + 1, [2]); await b.idle(15)
        assert len(b.of(0)) == 1 and not q(f) and q(f + 1), "the event is consumed, the level stays"
        await b.step(op_ev=1); await b.idle(6); assert len(b.of(1)) == 1 and q(f + 1)
        await b.step(x_pop=1 << f + 1 | 1 << f); await b.idle(6); assert not q(f + 1) and not q(f) and len(b.of(0)) == 1
