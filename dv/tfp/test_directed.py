"""Directed checks V-1 to V-9 (Arch_input_DV file 01). Expected values come from the TIA datasheet
v0.6 (4.5, 9) and the pool datasheet v0.3 (1.x, 2.4), not from the reference model.
"Fire" is the clock in which a rule is evaluated and wins."""
import os, random
from collections import deque
from itertools import permutations
import cocotb
from tfp_lib import Bench, model_image, u

SEED = int(os.environ.get("SEED", 1))
S0 = [0, 2, 4, 6]                     # operator event used by slot s (t0.ev0, t1.ev0 ...)
NAMES = ["t0.ev0", "t1.ev0", "t2.ev0", "t3.ev0"]


class Run(Bench):
    async def go(self, src, start=True):
        await self.reset()
        img = model_image(src)
        await self.load_image(img)
        await self.flush()
        await self.init_regs(0)
        self.fires, self.states = [], []          # (clock, slot, index, state)
        for _ in range(4):
            await self.step()
        if start:
            await self.step(start=1)
        return img

    async def step(self, **kw):
        base = dict(start=0, ovf_clr=0, op_ev=0, gp_src=0, x_push=0, x_pop=0, x_wc=0, x_wd=0, x_rr=0, x_rw=0)
        base.update(kw)
        self.set(**base)
        await self.half()
        f, i, st = u(self.dut.o_fire), u(self.dut.o_idx), u(self.dut.o_state)
        for s in range(4):
            if f >> s & 1:
                self.fires.append((self.t, s, i >> 2 * s & 3, st >> 5 * s & 31))
        self.probe()
        await self.edge()

    def probe(self):
        pass

    async def idle(self, n):
        for _ in range(n):
            await self.step()

    def of(self, slot):
        return [x for x in self.fires if x[1] == slot]


def hopper(slots, n=4, prio=None):
    """Slot s waits in A for its event, goes to B; only the last of B's n rules can fire."""
    out = []
    for s in slots:
        ev = NAMES[s]
        out += [f".slot {s} prio={prio[s] if prio else 1} start=A", ".state A", f"  when ev:{ev} -> nop -> B", ".state B"]
        out += ["  when f7 -> nop"] * (n - 1) + ["  when TRUE -> nop -> C", ".state C", f"  when ev:{ev} -> nop -> A"]
    return "\n".join(out)


@cocotb.test()
async def v1_event_to_fire(dut):
    b = Run(dut)
    for pos in (0, 14, 34):                       # low, middle and last operator event
        await b.go(f".sig e = {pos} event\n.slot 0 prio=1 start=A\n.state A\n  when ev:e -> nop")
        await b.idle(20); b.fires.clear()
        t = b.t
        await b.step(op_ev=1 << pos); await b.idle(10)
        assert [x[0] - t for x in b.fires] == [2], b.fires


@cocotb.test()
async def v2_state_change_latency(dut):
    b = Run(dut)
    for s in range(4):
        for n in (1, 2, 3, 4):
            await b.go(hopper([s], n))
            await b.idle(30); b.fires.clear()
            await b.step(op_ev=1 << S0[s]); await b.idle(30)
            (t0, *_), (t1, _, idx, _) = b.of(s)[:2]
            assert (t1 - t0, idx) == (4 + n - 1, n - 1), (s, n, b.fires)


@cocotb.test()
async def v3_four_reloads(dut):
    b = Run(dut)
    await b.go(hopper(range(4), 4))
    await b.idle(60); b.fires.clear()
    await b.step(op_ev=sum(1 << e for e in S0)); await b.idle(60)
    t0 = {x[0] for x in b.fires if x[3] == 0}
    assert len(t0) == 1, b.fires
    lat = sorted(x[0] - min(t0) for x in b.fires if x[3] == 1)
    assert lat == [7, 12, 17, 22], lat


async def order_after(b, prio):
    await b.go(hopper(range(4), 4, prio))
    await b.idle(60); b.fires.clear()
    await b.step(op_ev=sum(1 << e for e in S0)); await b.idle(60)
    return [x[1] for x in b.fires if x[3] == 1]


@cocotb.test()
async def v4a_priority_order(dut):
    b = Run(dut)
    for prio in permutations(range(4)):
        got = await order_after(b, prio)
        assert got == sorted(range(4), key=lambda s: -prio[s]), (prio, got)


@cocotb.test()
async def v4b_round_robin(dut):
    """Equal priority: every slot gets its turn; the slot served last is served last next time."""
    b = Run(dut)
    await b.go(hopper(range(4), 4))
    await b.idle(60)
    # move the round-robin pointer with a single reload of slot k, then let all four compete
    for k in (0, 1, 2, 3, 1, 3):
        for s in range(4):                        # bring every slot back to state A
            for _ in range(2):
                if u(dut.o_state) >> 5 * s & 31: await b.step(op_ev=1 << S0[s])
                await b.idle(30)
        for _ in range(2):                        # A -> B -> C -> A for slot k only
            await b.step(op_ev=1 << S0[k]); await b.idle(40)
        b.fires.clear()
        await b.step(op_ev=sum(1 << e for e in S0)); await b.idle(60)
        got = [x[1] for x in b.fires if x[3] == 1]
        assert got == [(k + 1 + i) % 4 for i in range(4)], (k, got)


@cocotb.test()
async def v4c_not_preemptive(dut):
    """A running low-priority reload finishes; the high-priority slot is served next."""
    b = Run(dut)
    for d in range(1, 6):
        await b.go(hopper([0, 1], 4, [0, 3, 0, 0]))
        await b.idle(40); b.fires.clear()
        await b.step(op_ev=1 << S0[0]); await b.idle(d - 1)
        await b.step(op_ev=1 << S0[1]); await b.idle(40)
        a, c = b.of(0), b.of(1)
        assert a[1][0] - a[0][0] == 7, (d, b.fires)
        assert 7 <= c[1][0] - c[0][0] <= 7 + 5, (d, b.fires)


@cocotb.test()
async def v4d_abort_and_chain(dut):
    """A chain of pass-through states costs 4 clocks per hop although every state holds 4 rules:
    the slot's own state change aborts the rest of its reload. Alone, and with a slot of lower
    priority reloading all the time (datasheet: at most one foreign reload in the way)."""
    chain = [".slot 0 prio=3 start=A", ".state A", "  when ev:t0.ev0 -> nop -> H1"]
    for i in range(1, 7):
        chain += [f".state H{i}", f"  when TRUE -> nop -> H{i + 1}"] + ["  when f7 -> nop"] * 3
    chain += [".state H7", "  when f7 -> nop"]
    b = Run(dut)
    await b.go("\n".join(chain))
    await b.idle(40); b.fires.clear()
    await b.step(op_ev=1); await b.idle(60)
    t = [x[0] for x in b.of(0)]
    assert [y - x for x, y in zip(t, t[1:])] == [4] * 6, t
    noise = [".slot 1 prio=0 start=P", ".state P"] + ["  when f7 -> nop"] * 3 + ["  when TRUE -> nop -> Q", ".state Q"] \
        + ["  when f7 -> nop"] * 3 + ["  when TRUE -> nop -> P"]
    worst = 0
    for d in range(10):
        await b.go("\n".join(chain + noise))
        await b.idle(40 + d); b.fires.clear()
        await b.step(op_ev=1); await b.idle(80)
        t = [x[0] for x in b.of(0)]
        assert len(t) == 7, t
        worst = max(worst, max(y - x for x, y in zip(t, t[1:])))
    dut._log.info(f"RESULT worst hop with a foreign 4-rule reload: {worst} clocks (datasheet 4 + up to 4)")
    assert worst <= 8, worst


ONE = ".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> nop"


@cocotb.test()
async def v5_event_with_consume(dut):
    b = Run(dut)
    await b.go(ONE); await b.idle(20)
    for n in (2, 3, 10):                          # pulses in consecutive clocks: each meets the
        b.fires.clear()                           # consume of the one before
        for _ in range(n): await b.step(op_ev=1)
        await b.idle(10)
        assert len(b.fires) == n and not u(dut.o_ovf), (n, b.fires)


@cocotb.test()
async def v6_overflow(dut):
    b = Run(dut)
    await b.go(ONE); await b.idle(20)
    for gap in (0, 1, 2, 7):
        b.set(halt_req=1); await b.idle(5); b.fires.clear()
        await b.step(op_ev=1); await b.idle(gap)
        assert not u(dut.o_ovf)
        await b.step(op_ev=1); await b.idle(4)
        assert u(dut.o_ovf), gap
        b.set(halt_req=0); await b.idle(10)
        assert len(b.fires) == 1, b.fires          # the two merged into one
        assert u(dut.o_ovf)                       # sticky
        await b.step(ovf_clr=1); await b.idle(1)
        assert not u(dut.o_ovf)


@cocotb.test()
async def v7_register_visibility(dut):
    b = Run(dut)
    cases = [(f"when r{n}==0 -> nop -> B", f"mov r{n}, #0", f"mov r{n}, #5", 2, "") for n in range(4)]
    cases += [("when r0==1 -> nop -> B", "mov r0, #1", "mov r0, #5", 2, ""),
              ("when cu -> nop -> B", "mov r5, #9", "mov r5, #5", 3, ".cu r5 == 9"),
              ("when cu -> nop -> B", "mov r6, #2", "mov r6, #9", 3, ".cu r6 < 3 mask=0x7f")]
    for test, act, init, want, cu in cases:
        await b.go(f".slot 0 prio=1 start=I\n{cu}\n.state I\n  when TRUE -> {init} -> A\n"
                   f".state A\n  {test}\n  when ev:t0.ev0 -> {act}\n.state B\n  when f7 -> nop")
        await b.idle(40); b.fires.clear()
        await b.step(op_ev=1); await b.idle(12)
        t = [(x[0], x[2]) for x in b.fires]
        assert len(t) == 2 and t[0][1] == 1 and t[1][1] == 0 and t[1][0] - t[0][0] == want, (test, t)


@cocotb.test()
async def v8_halt(dut):
    """Halt at every offset around a state change, for each slot, alone and with all slots reloading."""
    b = Run(dut)
    e = dut.u_t.g_fl.u_eng
    worst = 0
    for slots in ([0], [2], [0, 1, 2, 3]):
        for off in range(0, 28):
            await b.go(hopper(slots, 4)); await b.idle(60); b.fires.clear()
            bad = []
            hs = slots[-1]
            def probe():
                ack = u(dut.o_ack) >> hs & 1
                if ack and u(e.rd_v) and u(e.rd_slot) == hs: bad.append(b.t)
            b.probe = probe
            await b.step(op_ev=sum(1 << S0[s] for s in slots)); await b.idle(off)
            b.set(halt_req=1 << hs)
            t0 = b.t
            for _ in range(40):
                await b.step(op_ev=1 << S0[hs] if b.t == t0 + 12 else 0)   # an event while halted
                if u(dut.o_ack) >> hs & 1: break
            worst = max(worst, b.t - t0)
            assert u(dut.o_ack) >> hs & 1, "no ack"
            n = len(b.of(hs))
            await b.step(op_ev=1 << S0[hs]); await b.idle(30)
            assert len(b.of(hs)) == n, "fired while halted"
            assert u(dut.o_evq) >> S0[hs] & 1, "event lost while halted"
            assert not bad, f"rules of the slot read after its ack: {bad}"
            b.set(halt_req=0); await b.idle(40)
            assert len(b.of(hs)) > n, "slot did not resume"
            others = [s for s in slots if s != hs]
            assert all(len(b.of(s)) >= 2 for s in others), "another slot was stopped"
            b.probe = lambda: None
    dut._log.info(f"RESULT worst halt request to acknowledge: {worst} clocks")


class RefFifo:
    """Queue reference from pool datasheet 1.5: committed / released marks on one list."""
    def __init__(self, txn):
        self.txn, self.log, self.com, self.rd, self.rel = txn, [], 0, 0, 0
    def used(self): return len(self.log) - (self.rel if self.txn else self.rd)
    def visible(self): return self.com if self.txn else len(self.log)


@cocotb.test()
async def v9a_pool_random(dut):
    """All 12 FIFOs, held pushes, random pops and transactions, phases that fill and that drain."""
    r = random.Random(SEED)
    b = Run(dut)
    await b.go(ONE, start=False)
    ref = [RefFifo(f < 4) for f in range(12)]
    held, wraps, fulls, empt, tx = {}, [0] * 12, set(), set(), [0] * 4
    N = int(os.environ.get("POOL_CLOCKS", 40000))
    lastpop = [-9] * 12; mingap = 99
    for n in range(N):
        fill = (n // 4000) % 2 == 0
        pp, po = (.09, .01) if fill else (.02, .12)
        # held entries stay; a FIFO with a transaction strobe in this clock gets no push or pop, so
        # that no result depends on a same-clock order the datasheet leaves open
        t = {f: r.randrange(4) for f in range(4) if r.random() < .02 and f not in held}
        for f in range(12):
            if f not in held and f not in t and r.random() < pp and ref[f].used() < 64:
                held[f] = r.getrandbits(12)
        pop = sum(1 << f for f in range(12) if f not in t and r.random() < po)
        k = [sum(1 << f for f, c in t.items() if c == i) for i in range(4)]
        b.set(start=0, x_push=sum(1 << f for f in held), x_din=sum(d << 12 * f for f, d in held.items()),
              x_pop=pop, x_wc=k[0], x_wd=k[1], x_rr=k[2], x_rw=k[3])
        await b.half()
        rdy, emp, full = u(dut.o_push_ready), u(dut.o_empty), u(dut.o_full)
        head = str(dut.o_dout.value)
        assert bin(rdy).count("1") <= 1 and not rdy & ~sum(1 << f for f in held), "ready without push"
        for f in range(12):
            q = ref[f]
            if not emp >> f & 1:
                assert q.rd < q.visible(), f"clock {n} FIFO {f}: an entry shows that is not visible"
                h = int(head[143 - (12 * f + 11): 144 - 12 * f], 2)
                assert h == q.log[q.rd], f"clock {n} FIFO {f}: head {h:03x}, expected {q.log[q.rd]:03x}"
            assert (full >> f & 1) == (q.used() - (0 if q.txn or emp >> f & 1 else 0) >= 64) or not q.txn, f"full FIFO {f}"
            if full >> f & 1: fulls.add(f); assert not rdy >> f & 1, "accepted when full"
            if emp >> f & 1: empt.add(f)
            if pop >> f & 1 and not emp >> f & 1:
                q.rd += 1; mingap = min(mingap, n - lastpop[f]); lastpop[f] = n
            if rdy >> f & 1:
                q.log.append(held.pop(f)); wraps[f] = len(q.log) // 64
        for f, c in t.items():
            q = ref[f]; tx[c] += 1
            if c == 0: q.com = len(q.log)
            elif c == 1: del q.log[q.com:]
            elif c == 2: q.rel = q.rd
            else: q.rd = q.rel
        await b.edge()
    # drain: everything visible must come out
    b.set(x_push=0, x_wc=15, x_wd=0, x_rr=0, x_rw=0, x_pop=0); await b.clock()
    for q in ref[:4]: q.com = len(q.log)
    b.set(x_wc=0)
    if held:                                      # entries still offered were withdrawn above
        held.clear()
    for n in range(64 * 12 * 5):
        b.set(x_pop=0xFFF); await b.half()
        emp, head = u(dut.o_empty), str(dut.o_dout.value)
        for f in range(12):
            if not emp >> f & 1:
                q = ref[f]
                assert int(head[143 - (12 * f + 11): 144 - 12 * f], 2) == q.log[q.rd]
                q.rd += 1
        await b.edge()
    left = [q.visible() - q.rd for q in ref]
    assert left == [0] * 12, f"entries lost: {left}"
    dut._log.info(f"RESULT entries {[len(q.log) for q in ref]}, wraps {wraps}, txn {tx}, "
                  f"FIFOs full {sorted(fulls)}, empty {sorted(empt)}, min pop spacing {mingap}")
    assert min(wraps) >= 2 and len(fulls) == 12 and len(empt) == 12 and min(tx) > 10


@cocotb.test()
async def v9b_pop_rate_and_capacity(dut):
    b = Run(dut)
    await b.go(ONE, start=False)
    cap = []
    for f in range(12):
        n = 0
        for i in range(400):                      # push until nothing is accepted any more
            b.set(x_push=1 << f, x_din=(n & 0xFFF) << 12 * f); await b.half()
            n += u(dut.o_push_ready) >> f & 1
            await b.edge()
        b.set(x_push=0); cap.append(n)
        assert u(dut.o_full) >> f & 1
        if f < 4:
            b.set(x_wc=1 << f); await b.clock(); b.set(x_wc=0)
        await b.idle(6)
        got, t = [], []
        for i in range(400):
            b.set(x_pop=1 << f); await b.half()
            if not u(dut.o_empty) >> f & 1:
                s = str(dut.o_dout.value); got.append(int(s[143 - (12 * f + 11): 144 - 12 * f], 2)); t.append(b.t)
            await b.edge()
        b.set(x_pop=0)
        assert got == list(range(n)), (f, n, len(got))
        assert {y - x for x, y in zip(t, t[1:])} == {3}, f"pop spacing {t}"
        if f < 4:                                 # popped but not released: still full
            assert u(dut.o_full) >> f & 1, "space freed before release"
            b.set(x_rr=1 << f); await b.clock(); b.set(x_rr=0); await b.idle(2)
        assert not u(dut.o_full) >> f & 1
    dut._log.info(f"RESULT entries accepted into an idle, undrained FIFO: {cap}")


@cocotb.test()
async def v9c_txn_controls(dut):
    b = Run(dut)
    await b.go(ONE, start=False)
    async def push(f, vals):
        for v in vals:
            while True:
                b.set(x_push=1 << f, x_din=v << 12 * f); await b.half()
                ok = u(dut.o_push_ready) >> f & 1
                await b.edge()
                if ok: break
        b.set(x_push=0)
    async def strobe(**k):
        b.set(**k); await b.clock(); b.set(x_wc=0, x_wd=0, x_rr=0, x_rw=0)
    async def read(f, n=99):
        out = []
        for _ in range(4 * min(n, 70) + 8):
            if len(out) == n: break
            await b.half()
            if not u(dut.o_empty) >> f & 1:
                s = str(dut.o_dout.value); out.append(int(s[143 - (12 * f + 11): 144 - 12 * f], 2))
                b.set(x_pop=1 << f); await b.half()
            await b.edge(); b.set(x_pop=0)
        return out
    for f in range(4):
        await push(f, [1, 2, 3]); await b.idle(10)
        assert u(dut.o_empty) >> f & 1, "uncommitted entries visible"
        await strobe(x_wd=1 << f); await push(f, [4, 5]); await strobe(x_wc=1 << f); await b.idle(6)
        assert await read(f) == [4, 5]
        await strobe(x_rw=1 << f)
        assert u(dut.o_empty) >> f & 1, "old head after rewind"
        assert await read(f) == [4, 5], "rewind"
        await strobe(x_rr=1 << f); await strobe(x_rw=1 << f); await b.idle(6)
        assert await read(f) == [], "released entries came back"
        await push(f, [6]); await strobe(x_wc=1 << f, x_wd=1 << f); await b.idle(6)
        assert await read(f) == [], "drop must win over commit"
        # rewind at every offset around a landing
        for off in range(9):
            await push(f, [7, 8, 9]); await strobe(x_wc=1 << f)
            got = []
            for i in range(off): await b.clock()
            assert (await read(f, 1)) == [7]
            for i in range(off): await b.clock()
            await strobe(x_rw=1 << f)
            assert await read(f) == [7, 8, 9], off
            await strobe(x_rr=1 << f)
    # FIFOs 4-11: strobes do nothing
    for f in range(4, 12):
        await push(f, [1, 2, 3]); await strobe(x_wd=1 << f); await strobe(x_rw=1 << f); await b.idle(6)
        assert await read(f) == [1, 2, 3]


@cocotb.test()
async def compare_unit(dut):
    """5.3: (left & mask) OP (immediate or register, same mask), all four operators, values near equality."""
    r = random.Random(SEED); b = Run(dut)
    await b.go(ONE, start=False)
    seen = set()
    for _ in range(400):
        cfg, regs = [], [r.randrange(256) for _ in range(32)]
        for s in range(4):
            l, op, isreg, m, imm = r.randrange(8), r.randrange(4), r.getrandbits(1), r.choice([255, 127, r.randrange(256)]), r.randrange(256)
            k = r.randrange(8)
            if r.random() < .6:                    # make both sides equal, or one apart
                v = (regs[8 * s + l] + r.choice([0, 0, 1, -1])) & 255
                if isreg and k != l: regs[8 * s + k] = v
                else: imm = v
            cfg.append((l, op, isreg, m, imm, k))
            await b.cfg(0x300 + 2 * s, l | isreg << 3 | (k if isreg else imm) << 4 | m << 12 | op << 20)
        await b.init_regs(sum(v << 8 * i for i, v in enumerate(regs)))
        await b.idle(2); await b.half()
        for s, (l, op, isreg, m, imm, k) in enumerate(cfg):
            x, y = regs[8 * s + l] & m, (regs[8 * s + k] if isreg else imm) & m
            want = [x == y, x != y, x < y, x >= y][op]
            assert u(dut.u_t.g_fl.u_eng.g_slot[s].cu) & 1 == want, (s, x, "== != < >=".split()[op], y)
            seen.add((op, (x > y) - (x < y)))
        await b.edge()
    assert len(seen) == 12


@cocotb.test()
async def push_same_fifo(dut):
    """Fabric 2.1: slots pushing one FIFO in the same clock: one entry, the lower slot's; tag = slot number."""
    b = Run(dut)
    for lo in range(4):
        for hi in range(lo + 1, 4):
            src = "\n".join(f".slot {s} prio=1 start=A\n.state A\n  when ev:{NAMES[s]} -> mov r0, #{0x50 + s} ; push 9" for s in (lo, hi))
            await b.go(src); await b.idle(20)
            got = []
            def probe():
                if u(dut.o_push_ready) >> 9 & 1: got.append(int(str(dut.o_fdin.value)[143 - 119: 144 - 108], 2))
            b.probe = probe
            await b.step(op_ev=1 << S0[lo] | 1 << S0[hi]); await b.idle(10)
            assert got == [lo << 8 | 0x50 + lo], (lo, hi, got)
            await b.step(op_ev=1 << S0[hi]); await b.idle(10)
            assert got[1:] == [hi << 8 | 0x50 + hi]


@cocotb.test()
async def v96_start_clears_events(dut):
    """TIA 4.3, R-FIX-13: a start clears latched events and the overflow flag. A pulse reaches the latch one
    clock after it occurs, so pulses up to 2 clocks before the start are forgotten, later ones are kept."""
    b, bad = Run(dut), []
    for pos in (0, 14, 34):
        for off in range(-8, 4):
            await b.go(f".sig e = {pos} event\n.slot 0 prio=1 start=A\n.state A\n  when ev:e -> nop", start=False)
            for k in range(-8, 4): await b.step(start=int(k == 0), op_ev=int(k == off) << pos)
            await b.idle(20)
            if len(b.fires) != int(off >= -1): bad.append((pos, off, len(b.fires)))
    dut._log.info(f"RESULT (position, pulse relative to start, fires) that differ: {bad}")
    await b.go(ONE, start=False); await b.step(op_ev=1); await b.idle(3); await b.step(op_ev=1); await b.idle(3)
    assert u(dut.o_ovf); await b.step(start=1); await b.idle(20)
    assert not bad and not u(dut.o_ovf) and not b.fires


@cocotb.test()
async def v96_all_positions(dut):
    """Every event position but the head arrivals (35-46): random events, random latched/level modes, starts at
    random times. After a start only what arrives in the start clock is left; levels follow their input."""
    r = random.Random(f"{SEED}.v96"); b = Run(dut); care = (1 << 64) - 1 & ~(0xFFF << 35); starts = old = 0
    for _ in range(25):
        await b.go(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", start=False)
        for i in range(16): await b.cfg(0x580 + i, r.randrange(32))
        mode = r.getrandbits(64) | r.getrandbits(64); await b.cfg(0x500, mode)
        await b.idle(3); b.set(start=1); await b.clock(); b.set(start=0); await b.idle(2)
        for _ in range(12):
            for k in range(r.randrange(1, 25)):
                await b.step(op_ev=r.getrandbits(35) & r.getrandbits(35) & r.getrandbits(35), gp_src=r.getrandbits(32) & r.getrandbits(32))
            b.set(start=1, op_ev=r.getrandbits(35) & r.getrandbits(35), gp_src=r.getrandbits(32)); await b.half()
            q, new = u(dut.o_evq), u(dut.o_evin); await b.edge(); await b.half()
            assert not (u(dut.o_evq) ^ new) & care, f"left over: {(u(dut.o_evq) ^ new) & care:016x}"
            assert not u(dut.o_ovf); starts += 1; old += bin(q & mode & ~new & care).count("1")
            b.set(start=0); await b.edge()
            await b.idle(2)
    dut._log.info(f"RESULT {starts} starts, {old} old events removed")
    assert old > 1000


@cocotb.test()
async def v97_resume_keeps_events(dut):
    """An event latched while a slot is halted (alone or by the global halt) fires after the resume."""
    b = Run(dut)
    src = "\n".join(f".slot {s} prio=1 start=A\n.state A\n  when ev:{NAMES[s]} -> nop" for s in range(4))
    await b.go(src); await b.idle(20)
    for halt in (1, 2, 4, 8, 15):
        for s in range(4):
            b.set(halt_req=halt); await b.idle(6); b.fires.clear()
            await b.step(op_ev=1 << S0[s]); await b.idle(8)
            assert len(b.of(s)) == (not halt >> s & 1)
            b.set(halt_req=0); await b.idle(10)
            assert len(b.fires) == len(b.of(s)) == 1, (halt, s, b.fires)
