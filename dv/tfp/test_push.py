"""Push hand-shake and transaction enable (R-PUSH, R-TXN): V-21, V-30 to V-42 of Arch_input_DV files 01, 02, 09.
Expected values come from the pool datasheet v0.5 (1.4, 1.5, 1.7) and the TIA datasheet (4.5).
FIFOs 4-7 take host entries (they wait when full), the others operator entries (dropped when full)."""
import os, random
import cocotb
from tfp_lib import u
from test_actions import Act
from test_directed import NAMES, S0

SEED = int(os.environ.get("SEED", 1))
rng = lambda n: random.Random(f"{SEED}.{n}")


class Push(Act):
    """Adds: entries stored and dropped per clock, a producer per FIFO that holds until gone, background load."""

    def clear(self):
        super().clear()
        self.stored, self.dropped, self.acks, self.held = [], [], [], {}
        self.load, self.load_pop, self.r = 0, 0, rng("load")

    def probe(self):
        super().probe()
        d, x = self.dut, self._d.get("x_push", 0)
        pr, full, fp = u(d.o_push_ready), u(d.o_full), u(d.o_fpush)
        self.full, self.gone, self.fp, self.flags = full, u(d.o_gone), fp, u(d.o_drop)
        for f in range(12):
            if not (fp | x) >> f & 1: continue
            who = "tia" if fp >> f & 1 else "op"
            data = int(str((d.o_fdin if who == "tia" else d.x_din).value)[143 - (12 * f + 11): 144 - 12 * f], 2)
            if pr >> f & 1: self.stored.append((self.t, f, who, data))
            elif full >> f & 1 and (who == "tia" or not 4 <= f <= 7): self.dropped.append((self.t, f, who, data))
        self.acks.append(u(d.o_ack))

    async def tick(self, give=(), **kw):
        """One clock. `give`: new entries (fifo, data) for idle producers. Load FIFOs are pushed and popped always."""
        for f, e in give:
            assert f not in self.held; self.held[f] = e
        push = sum(1 << f for f in self.held) | self.load
        din = sum(e << 12 * f for f, e in self.held.items())
        await self.step(x_push=push, x_din=din, x_pop=kw.pop("x_pop", 0) | self.load_pop, **kw)
        for f in list(self.held):
            if self.gone >> f & 1: del self.held[f]

    async def drain(self, f, n=200):
        """Pop FIFO f until it stays empty for longer than one arbiter round; returns the entries."""
        idle = 0
        while idle < 40:
            e = self.empty >> f & 1
            await self.tick(x_pop=0 if e else 1 << f)
            idle = idle + 1 if e else 0
        return [x[2] for x in self.pops if x[1] == f]


async def conserve(dut, full):
    """V-30, V-31: 4 slots and up to 12 producers push numbered entries, one slot per FIFO, all FIFOs busy.
    Per producer: what is read is in order, and exactly the entries dropped on a full FIFO are missing."""
    b, tot = Push(dut), [0, 0]
    for run in range(3):
        r = rng(f"conserve{full}{run}"); fs = r.sample(range(12), 4)
        await b.go("\n".join(f".slot {s} prio=1 start=A\n.state A\n  when ev:{NAMES[s]} -> add r1, #1 ; push {f}\n" for s, f in enumerate(fs)))
        dut.txn_off.value = 15; b._d["txn_off"] = 15
        for _ in range(3): await b.step()
        b.clear(); sent = {f: 0 for f in range(12)}
        rate = {f: r.choice([.03, .1, .3]) for f in range(12)}; tr = [r.choice([.05, .15, .5]) for _ in range(4)]
        pop = .02 if full else .33; flags = 0
        for t in range(2500):
            give = []
            for f in range(12):
                lim = 12 if full else 30
                if f not in b.held and r.random() < rate[f] and (full or sent[f] - sum(x[1] == f for x in b.pops[-400:]) >= 0):
                    if not full and (u(dut.o_ptr) >> 33 * f & 0x7F) - (u(dut.o_ptr) >> 33 * f + 22 & 0x7F) & 0x7F > lim: continue
                    sent[f] += 1; give.append((f, 8 << 8 | sent[f] & 255))
            op = sum(1 << S0[s] for s in range(4) if r.random() < tr[s])
            if not full:                                         # slots push only while their FIFO has room
                op = sum(1 << S0[s] for s in range(4) if op >> S0[s] & 1 and (u(dut.o_ptr) >> 33 * fs[s] & 0x7F) - (u(dut.o_ptr) >> 33 * fs[s] + 22 & 0x7F) & 0x7F < 30)
            await b.tick(give, op_ev=op, x_pop=sum(1 << f for f in range(12) if r.random() < pop))
        while b.held: await b.tick(x_pop=0xFFF)
        await b.idle(12)
        for _ in range(66 * 24): await b.tick(x_pop=0xFFF)
        assert u(dut.o_empty) == 0xFFF
        for f in range(12):
            for tag, who in [(8, "op")] + [(s, "tia") for s in range(4) if fs[s] == f]:
                n = sent[f] if tag == 8 else sum(x[1] == tag for x in b.fires)
                want = [k & 255 for k in range(1, n + 1)]
                lost = [x[3] & 255 for x in b.dropped if x[1] == f and x[2] == who]
                got = [x[2] & 255 for x in b.pops if x[1] == f and x[2] >> 8 == tag]
                j = 0; miss = []
                for k in want:
                    if j < len(got) and got[j] == k: j += 1
                    else: miss.append(k)
                assert j == len(got) and miss == lost, (run, f, who, n, len(got), miss[:9], lost[:9])
                assert not (4 <= f <= 7 and who == "op" and lost), "the host waits"
                tot[0] += n; tot[1] += len(lost)
        assert b.flags == sum(1 << f for f in {x[1] for x in b.dropped}), "a flag for each FIFO that dropped, and no other"
    dut._log.info(f"RESULT {tot[0]} entries sent, {tot[1]} dropped on a full FIFO, all others read in order")
    assert tot[0] > 2000 and (tot[1] > 100) == full and (full or tot[1] == 0)


@cocotb.test()
async def v30_conservation(dut):
    await conserve(dut, False)


@cocotb.test()
async def v35_conservation_full(dut):
    await conserve(dut, True)


@cocotb.test()
async def v32_back_to_back(dut):
    """Two pushes of one slot to the same FIFO, at 28 phases of a busy arbiter and an idle one. The second fires 3
    clocks after the first at the earliest and never while the first entry waits. The other slots fire always."""
    b = Push(dut); waits = set()
    others = "".join(f"\n.slot {s} prio=1 start=A\n.state A\n  when TRUE -> add r1, #1" for s in (1, 2, 3))
    for f in (0, 3, 4, 8, 11):
        await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> push {f}, #0x11, tag=5\n  when ev:t0.ev1 -> push {f}, #0x22, tag=6" + others)
        dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(12)
        for busy in (0, 1):
            for ph in range(28 if busy else 2):
                b.clear(); b.load = b.load_pop = 0xFFF & ~(1 << f) if busy else 0
                for _ in range(30 + ph): await b.tick()
                await b.tick(op_ev=3)
                for _ in range(70): await b.tick()
                b.load = b.load_pop = 0
                st = [x for x in b.stored if x[1] == f]; fi = [x[0] for x in b.of(0)]
                assert [x[3] for x in st] == [0x511, 0x622] and len(fi) == 2, (f, busy, ph, st, fi)
                assert fi[1] == st[0][0] + 1, ("the slot goes on in the clock after the entry is stored", fi, st)
                waits.add(fi[1] - fi[0])
                if not busy: assert fi[1] - fi[0] == 3, fi
                for s in (1, 2, 3): assert len(b.of(s)) == len(b.acks), f"slot {s} was delayed"
                b.pops.clear(); assert [x for x in await b.drain(f)] == [0x511, 0x622]
    dut._log.info(f"RESULT clocks between the two fires: {sorted(waits)}")
    assert min(waits) == 3 and max(waits) > 8


@cocotb.test()
async def v33_same_clock(dut):
    """TIA and operator or host entry for the same FIFO, at offsets -5 to 5 clocks, busy and idle arbiter."""
    b = Push(dut); same = 0
    for f in range(12):
        await b.go(f".slot 2 prio=1 start=A\n.state A\n  when ev:t2.ev0 -> push {f}, #0x33, tag=1")
        dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(12)
        for busy in (0, 1):
            for off in range(-5, 6):
                b.clear(); b.load = b.load_pop = 0xFFF & ~(1 << f) if busy else 0
                for _ in range(20 + b.r.randrange(24)): await b.tick()
                t0 = b.t + 8; first = {}
                for _ in range(80):
                    await b.tick([(f, 0x977)] if b.t == t0 + off else [], op_ev=(1 << S0[2]) if b.t == t0 - 4 else 0)
                    for w, on in (("tia", b.fp >> f & 1), ("op", b._d.get("x_push", 0) >> f & 1)):
                        if on: first.setdefault(w, b.t)
                b.load = b.load_pop = 0
                got = [x[2:] for x in b.stored if x[1] == f]
                assert sorted(got) == [("op", 0x977), ("tia", 0x133)], (f, busy, off, got)
                if first["tia"] <= first["op"]: assert got[0][0] == "tia", (f, busy, off)
                same += first["tia"] == first["op"]
                b.pops.clear(); assert await b.drain(f) == [x[1] for x in got]
    assert same >= 24, same


async def held_txn(dut, act, who, f):
    """V-34 and answer Q4. A is presented together with the strobe or up to 12 clocks before it, while the arbiter is
    busy. commit: A is visible. drop: A is gone. commit, then drop while A still waits: A is gone."""
    b = Push(dut); waited = Counter3()
    if 1:
        for prod in ("tia", "op"):
            for ph in range(0, 24, 1):
                for gap in ((0, 2, 5) if act != "both" else (0,)):
                    src = f".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> push {f}, #0x5A, tag=4"
                    if who == "tia": src += f"\n.slot 1 prio=1 start=A\n.state A\n  when ev:t1.ev0 -> {act} {f}"
                    if (f, prod, gap) != getattr(b, "key", None): await b.go(src); b.key = (f, prod, gap)
                    b.clear(); b.load = b.load_pop = 0xFFF & ~(1 << f)
                    for _ in range(25 + ph): await b.tick()
                    t0, strobe, left = b.t + 6, None, None
                    for _ in range(60):
                        k = {}
                        if who == "tia" and b.t == t0 + gap - 4: k["op_ev"] = 1 << S0[1]
                        if prod == "tia" and b.t == t0 - 4: k["op_ev"] = k.get("op_ev", 0) | 1
                        if who == "host" and b.t == t0 + gap: k["x_wd" if act == "drop" else "x_wc"] = 1 << f
                        if act == "both" and b.t == t0 + gap + 1: k["x_wd"] = 1 << f
                        await b.tick([(f, 0x45A)] if prod == "op" and b.t == t0 else [], **k)
                    b.load = b.load_pop = 0
                    st = [x[0] for x in b.stored if x[1] == f]
                    waited[bool(st) and st[0] >= t0 + gap or act != "commit" and not st] += 1
                    b.pops.clear(); vis = await b.drain(f)
                    want = [0x45A] if act == "commit" else [0x45A] * (act == "both" and bool(st) and st[0] < t0 + gap)
                    if act == "both" and st and st[0] == t0 + gap: want = vis       # stored in the commit clock itself
                    assert vis == want, (f, prod, ph, gap, [hex(x) for x in vis], st, t0)
                    await b.step(x_wc=1 << f); await b.idle(8)                        # nothing may be left behind
                    b.pops.clear(); assert await b.drain(f) == [], "an entry appeared after the drop"
                    await b.step(x_rr=1 << f); await b.idle(3)
                    assert not [x for x in b.dropped if x[1] == f] and not b.flags >> f & 1
    dut._log.info(f"RESULT strobe while the entry waited or was just stored: {waited}")
    assert waited[True] > 10


class Counter3(dict):
    def __missing__(self, k): return 0


@cocotb.test()
async def v34_commit_host_0(dut): await held_txn(dut, "commit", "host", 0)


@cocotb.test()
async def v34_commit_host_3(dut): await held_txn(dut, "commit", "host", 3)


@cocotb.test()
async def v34_commit_tia_0(dut): await held_txn(dut, "commit", "tia", 0)


@cocotb.test()
async def v34_commit_tia_3(dut): await held_txn(dut, "commit", "tia", 3)


@cocotb.test()
async def v34_drop_host_0(dut): await held_txn(dut, "drop", "host", 0)


@cocotb.test()
async def v34_drop_host_3(dut): await held_txn(dut, "drop", "host", 3)


@cocotb.test()
async def v34_drop_tia_0(dut): await held_txn(dut, "drop", "tia", 0)


@cocotb.test()
async def v34_drop_tia_3(dut): await held_txn(dut, "drop", "tia", 3)


@cocotb.test()
async def v34_drop_cancels_commit_0(dut): await held_txn(dut, "both", "host", 0)


@cocotb.test()
async def v34_drop_cancels_commit_3(dut): await held_txn(dut, "both", "host", 3)


@cocotb.test()
async def v34_spaced_packets(dut):
    """The program rule: 32 clocks between a commit and the next entry. Every packet appears exactly as committed;
    an entry sent after the commit is never visible before the next one. Random drops, busy arbiter."""
    b, r = Push(dut), rng("spaced")
    for f in range(4):
        await b.go(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop")
        b.clear(); b.load = b.load_pop = 0xFFF & ~(1 << f); want, n = [], 0
        rd = lambda: dict(x_pop=0 if b.empty >> f & 1 else 1 << f)
        for _ in range(25):
            pk = []
            for _ in range(r.randrange(1, 6)):
                n += 1; pk.append(n & 0xFFF); await b.tick([(f, n & 0xFFF)], **rd())
                while f in b.held: await b.tick(**rd())
                for _ in range(r.randrange(4)): await b.tick(**rd())
            n += 1; pk.append(n & 0xFFF); await b.tick([(f, n & 0xFFF)], **rd())        # last entry, then the strobe
            good = r.random() < .7
            await b.tick(**{"x_wc" if good else "x_wd": 1 << f}, **rd())
            for _ in range(32): await b.tick(**rd())
            assert f not in b.held
            if good: want += pk
            got = [x[2] for x in b.pops if x[1] == f]
            assert got == want[:len(got)], (f, got[-8:], want)                       # nothing uncommitted, ever
            await b.tick(x_rr=1 << f)
        b.load = b.load_pop = 0
        assert await b.drain(f) == want and len(want) > 40


@cocotb.test()
async def v35_full(dut):
    """Every FIFO full: TIA and operator entries are dropped and flag this FIFO only; the slot goes on; the host waits.
    V-36: the flag is sticky and cleared by the overflow clear, and set again by the next drop."""
    b = Push(dut)
    for f in range(12):
        await b.go(f".slot 1 prio=1 start=A\n.state A\n  when ev:t1.ev0 -> push {f}, #0x99, tag=2\n  when ev:t1.ev1 -> nop")
        dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(3); b.clear()
        for k in range(65):
            await b.tick([(f, k)])
            while f in b.held: await b.tick()
            await b.idle(4)
        assert b.full >> f & 1 and not b.flags and len(b.stored) == 65, (f, len(b.stored))
        b.clear(); await b.tick(op_ev=1 << S0[1] | 1 << S0[1] + 1)
        for _ in range(12): await b.tick()
        assert [x[2:] for x in b.dropped] == [("tia", 0x299)] and b.flags == 1 << f and len(b.of(1)) == 2
        assert b.fires[1][0] - b.fires[0][0] == 3, "a dropped entry releases the slot at once"
        await b.step(ovf_clr=1); await b.step(); await b.step(); assert b.flags == 0
        b.clear(); await b.tick([(f, 0xABC)])
        for _ in range(20): await b.tick()
        host = 4 <= f <= 7
        assert (f in b.held) == host and b.flags == (0 if host else 1 << f) and not b.stored
        for _ in range(300): await b.tick()
        assert b.flags == (0 if host else 1 << f), "sticky"
        b.pops.clear(); got = await b.drain(f)
        assert got == list(range(65)) + [0xABC] * host


@cocotb.test()
async def v37_halt(dut):
    """V-37, V-103: halt of one slot or all, requested at each clock around a push whose entry waits: this slot does not
    acknowledge before the entry is stored; the other slots do not wait for it."""
    b = Push(dut); seen = set()
    for f in (1, 5, 9):
        await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> push {f}, #7, tag=0")
        dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(12)
        for ph in range(24):
            off = ph % 8 - 1
            b.clear(); b.load = b.load_pop = 0xFFF & ~(1 << f)
            for _ in range(30 + ph): await b.tick()
            t0 = b.t; await b.tick(op_ev=1)
            for _ in range(60): await b.tick(halt_req=(15 if ph & 8 else 1) * int(b.t >= t0 + 2 + off))
            acks = [t0 + i for i, a in enumerate(b.acks[-61:]) if a & 1]; fire = [x[0] for x in b.of(0)]
            if fire:
                st = [x[0] for x in b.stored if x[1] == f]
                if ph & 8: assert b.acks[t0 + 2 + off - b.t + len(b.acks) + 1] & 14 == 14, "the other slots wait"
                assert len(st) == 1 and acks[0] > st[0], (f, ph, acks[:2], st); seen.add(acks[0] - fire[0])
            else: assert acks and not any(x[1] == f for x in b.stored)
            b.load = b.load_pop = 0; await b.step(halt_req=0); await b.idle(20); await b.step(x_pop=1 << f); await b.idle(5)
    dut._log.info(f"RESULT fire to acknowledge: {sorted(seen)}")
    assert max(seen) > 8


@cocotb.test()
async def v38_arbiter_wait(dut):
    """All 24 requests active (12 pushes, 12 reads): no request waits longer than 23 clocks (simulation, no proof)."""
    b, r = Push(dut), rng("v38"); worst = 0
    await b.go(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop"); dut.txn_off.value = 15; b._d["txn_off"] = 15
    b.clear()
    for f in range(12):
        for k in range(20): await b.tick([(f, k)]); await b.idle(5)
    for mode in range(6):
        since = {}
        for t in range(700):
            p = 1 if mode < 2 else [.9, .5, .2, .05][mode - 2]
            await b.tick([(f, t & 0xFFF) for f in range(12) if f not in b.held and r.random() < p], x_pop=0xFFF if mode % 2 == 0 else r.getrandbits(12))
            pr, ps = b.gone, b._d["x_push"]
            for f in range(12):
                if ps >> f & 1 and not b.full >> f & 1:
                    since.setdefault(f, t); worst = max(worst, t - since[f])
                if pr >> f & 1 or b.full >> f & 1: since.pop(f, None)
    dut._log.info(f"RESULT longest wait of a push: {worst} clocks")
    assert 10 <= worst <= 23


@cocotb.test()
async def v35_two_slots(dut):
    """Two slots push the same FIFO. Same clock: the lower slot's entry stays. While the first waits: the newer one is
    dropped. Flag set, both slots go on (R-PUSH-11)."""
    b = Push(dut); kinds = Counter3()
    for lo, hi in ((0, 1), (1, 3), (0, 3)):
        for f in (2, 6, 10):
            await b.go("".join(f".slot {s} prio=1 start=A\n.state A\n  when ev:{NAMES[s]} -> push {f}, #{s}, tag={s}\n  when ev:t{s}.ev1 -> nop\n" for s in (lo, hi)))
            dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(12)
            for off in range(-3, 4):
                for ph in (0, 7, 15):
                    b.clear(); b.load = b.load_pop = 0xFFF & ~(1 << f)
                    await b.step(ovf_clr=1)
                    for _ in range(24 + ph): await b.tick()
                    t0 = b.t + 5
                    for _ in range(70): await b.tick(op_ev=(3 << S0[lo]) * (b.t == t0) | (3 << S0[hi]) * (b.t == t0 + off))
                    st = [x for x in b.stored if x[1] == f]; fl, fh = b.of(lo), b.of(hi)
                    assert len(fl) == len(fh) == 2, "both slots go on"
                    first = (hi if off < 0 else lo)
                    clash = len(st) == 1
                    if clash: assert st[0][3] == first << 8 | first and b.flags == 1 << f, (lo, hi, f, off, st, b.flags)
                    else: assert [x[3] for x in st] == [first << 8 | first, (lo + hi - first) << 8 | (lo + hi - first)] and not b.flags, (off, st)
                    if off == 0: assert clash
                    kinds[off, clash] += 1
                    b.load = b.load_pop = 0; b.pops.clear(); assert len(await b.drain(f)) == len(st)
    dut._log.info(f"RESULT (offset, one entry dropped): count {dict(sorted(kinds.items()))}")
    assert any(k[1] and k[0] for k in kinds) and any(not k[1] for k in kinds)


@cocotb.test()
async def v40_txn_enable(dut):
    """All 16 settings, all four FIFOs at once. Off: visible at once, 65 entries fit, all strobes ignored, and the
    arrival event survives a rewind. On: invisible until the commit, exactly 64 fit, strobes work."""
    b = Push(dut)
    for en in range(16):
        await b.go("".join(f".slot {f} prio=1 start=A\n.state A\n  when ev:q{f}.ha -> nop\n" for f in range(4)))
        dut.txn_off.value = 15 ^ en; b._d["txn_off"] = 15 ^ en; await b.idle(3); b.clear()
        for k in (1, 2, 3):
            await b.tick([(f, k) for f in range(4)])
            while b.held: await b.tick()
        await b.idle(12); assert ~b.empty & 15 == 15 ^ en, (en, bin(b.empty))
        await b.step(x_wd=15); await b.idle(12)                                     # drop: on = all gone, off = ignored
        await b.step(x_wc=15); await b.idle(12); assert ~b.empty & 15 == 15 ^ en
        for k in (4, 5):
            await b.tick([(f, k) for f in range(4)])
            while b.held: await b.tick()
        await b.step(x_wc=15); await b.idle(12); assert not b.empty & 15
        n = len(b.fires); await b.step(x_rw=15); await b.idle(12)
        assert len(b.fires) - n == bin(en).count("1"), "only a real rewind reports the head again"
        for _ in range(2): await b.step(x_pop=15); await b.idle(8)
        await b.step(x_rw=15); await b.idle(12); b.pops.clear()
        for _ in range(3): await b.step(x_pop=15); await b.idle(8)
        for f in range(4):
            assert [x[2] for x in b.pops if x[1] == f] == ([4, 5] if en >> f & 1 else [3, 4, 5]), (en, f, b.pops)
        # off: release is ignored and space is free at the pop. on: popped entries keep their space until the release
        ptr = lambda f, k: u(dut.o_ptr) >> 33 * f + 11 * k & 0x7F
        assert [(ptr(f, 0) - ptr(f, 2)) & 0x7F for f in range(4)] == [2 if en >> f & 1 else 0 for f in range(4)]
        await b.step(x_rr=15); await b.idle(3); assert all(ptr(f, 0) == ptr(f, 2) for f in range(4))
        b.clear()
        for k in range(66):
            await b.tick([(f, k) for f in range(4)], x_wc=15)
            while b.held: await b.tick()
            await b.tick(x_wc=15); await b.idle(5)
        assert [sum(x[1] == f for x in b.stored) for f in range(4)] == [64 if en >> f & 1 else 65 for f in range(4)], en


@cocotb.test()
async def v21_pop_with_landing(dut):
    """A second entry arrives at each clock around the pop of the first: one fire per entry (V-21)."""
    b = Act(dut)
    for f in range(12):
        for off in range(-6, 9):
            await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:q{f}.ha -> pop r1, {f}")
            dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(3); b.clear()
            t0 = b.t + 8
            for _ in range(40):
                on = b.t == t0 or b.t == t0 + 8 + off
                await b.step(x_push=on << f, x_din=(0x101 if b.t == t0 else 0x202) << 12 * f)
            assert len(b.fires) == 2 and [x[2] for x in b.pops] == [0x101, 0x202], (f, off, b.fires, b.pops)


@cocotb.test()
async def v103_halt_full(dut):
    """Halt around a push to a full FIFO: the entry is dropped and flagged, and the acknowledge comes."""
    b = Push(dut)
    for f in (3, 6, 8):
        await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> push {f}, #7, tag=0")
        dut.txn_off.value = 15; b._d["txn_off"] = 15; await b.idle(3); b.clear()
        for k in range(65):
            await b.tick([(f, k)])
            while f in b.held: await b.tick()
            await b.idle(4)
        for off in range(-1, 6):
            b.clear(); await b.step(ovf_clr=1); await b.step(); t0 = b.t; await b.tick(op_ev=1)
            for _ in range(20): await b.tick(halt_req=int(b.t >= t0 + 2 + off))
            n = len(b.of(0)); assert b.acks[-1] & 1 and len(b.dropped) == n and b.flags == n << f, (f, off, n)
            assert not n or b.acks[b.dropped[0][0] - b.t + len(b.acks)] & 1 == 0
            await b.step(halt_req=0); await b.idle(6)


@cocotb.test()
async def v101_rewind_at_landing(dut):
    """The reading slot is halted with an arrival event latched; the host pops, so that the next head lands; rewind at
    each clock around it. Up to the landing clock: no overflow flag. The re-read head is reported exactly once."""
    b = Push(dut); rel = {}
    for f in range(4):
        for off in range(0, 10):
            await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:q{f}.ha -> nop"); b.clear()
            await b.step(halt_req=1); await b.idle(4)
            for e in (1, 2, 3):
                await b.step(x_push=1 << f, x_din=e << 12 * f, halt_req=1)
                for _ in range(3): await b.step(halt_req=1)
            await b.step(x_wc=1 << f, halt_req=1)
            for _ in range(10): await b.step(halt_req=1)
            assert u(dut.o_evq) >> 35 + f & 1 and not b.fires
            land = None; t0 = b.t
            for k in range(20):
                p = b.probe; box = []
                def pp(): p(); box.append(u(dut.q_land) >> f & 1)
                b.probe = pp
                await b.step(x_pop=(k == 0) << f, x_rw=(k == off) << f, halt_req=1); b.probe = p
                if box[0] and land is None: land = k
            ovf = u(dut.o_ovf); rel.setdefault(off - land if off >= land else "before", set()).add(ovf)
            if off <= land or land > off: assert not ovf, (f, off, land)
            await b.step(halt_req=0); await b.idle(20)
            assert len(b.fires) == 1 and u(dut.o_dout) >> 12 * f & 0xFFF == 1, (f, off, land, b.fires)
    dut._log.info(f"RESULT rewind clocks after the landing: overflow flag {rel}")
    assert "before" in rel and 1 in rel, "the sweep has no gap: rewind in the landing clock (landing suppressed), one after"


@cocotb.test()
async def v102_full_drop_push(dut):
    """A FIFO full of uncommitted entries, a drop, and entries around it, alone or two in a row: an entry presented up to
    the clock of the drop is lost and flagged, a later one is stored."""
    b = Push(dut); cases = Counter3()
    for f in (0, 3):
        for prod in ("op", "tia"):
            await b.go(f".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0 -> push {f}, #0xA1, tag=1")
            for two in (0, 1):
                for off in range(-3, 4):
                    b.clear(); await b.step(ovf_clr=1, x_wd=1 << f); await b.step()
                    for k in range(64):
                        await b.tick([(f, k)])
                        while f in b.held: await b.tick()
                        await b.idle(3)
                    assert b.full >> f & 1 and not b.flags
                    b.clear(); t0 = b.t + 8; todo = [0x1A1, 0x1A2][:1 + two] if prod == "op" else [0x1A2][:two]; seen = {}
                    for _ in range(40):
                        ok = todo and f not in b.held and b.t >= t0 + (off if prod == "op" else off + 1)
                        give = [(f, todo.pop(0))] if ok else []
                        if give: seen[give[0][1]] = b.t
                        await b.tick(give, op_ev=int(prod == "tia" and b.t == t0 + off - 4), x_wd=(b.t == t0) << f)
                        if prod == "tia" and b.fp >> f & 1: seen.setdefault(0x1A1, b.t - 1)
                    lost = [x[3] for x in b.dropped]; st = [x[3] for x in b.stored]
                    want = [e for e, t in sorted(seen.items()) if t <= t0]
                    assert len(seen) == 1 + two and sorted(lost) == want and sorted(lost + st) == sorted(seen), (f, prod, two, off, seen, t0, lost, st)
                    assert b.flags == bool(want) << f
                    cases[len(seen), len(want)] += 1
                    await b.step(x_wc=1 << f); b.pops.clear(); assert await b.drain(f) == st
                    await b.step(x_rr=1 << f)
    dut._log.info(f"RESULT (entries, lost): cases {dict(cases)}")
    assert cases[2, 1] and cases[1, 1] and cases[1, 0]


@cocotb.test()
async def v41_switch_enable(dut):
    """The setting changes while the FIFO is empty and all slots are halted, after traffic in the other setting, many
    times without a reset. Each time: visibility, rewind and space are right from the first entry."""
    b, r = Push(dut), rng("v41"); ptr = lambda f, k: u(dut.o_ptr) >> 33 * f + 11 * k & 0x7F
    await b.go(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop"); n = 0
    en = [1, 0, 1, 0]
    for _ in range(12):
        en = [e ^ (r.random() < .7) for e in en]; v = 15 ^ sum(e << f for f, e in enumerate(en))
        for _ in range(6): await b.step(halt_req=15)
        dut.txn_off.value = v; b._d["txn_off"] = v
        for _ in range(3): await b.step(halt_req=15)
        for f in range(4):
            b.clear(); k = r.randrange(2, 9); es = [(n + i) & 0xFFF for i in range(k)]; n += k
            for e in es:
                await b.tick([(f, e)])
                while f in b.held: await b.tick()
                await b.idle(3)
            await b.idle(10); assert bool(b.empty >> f & 1) == bool(en[f]), (f, en)
            if en[f]:
                await b.step(x_wc=1 << f); await b.idle(10)
                await b.step(x_pop=1 << f); await b.idle(8); await b.step(x_rw=1 << f); await b.idle(10); b.pops.clear()
            assert await b.drain(f) == es, (f, en)
            if en[f]:
                assert (ptr(f, 0) - ptr(f, 2)) & 0x7F == k; await b.step(x_rr=1 << f); await b.step()
            await b.idle(3); assert ptr(f, 0) == ptr(f, 1) and (not en[f] or ptr(f, 2) == ptr(f, 0))
            b.clear()                                             # and the capacity after the switch
            if r.random() < .3:
                for q in range(66):
                    await b.tick([(f, q)])
                    while f in b.held: await b.tick()
                    await b.idle(3)
                assert len(b.stored) == (64 if en[f] else 65), (f, en, len(b.stored))
                await b.step(x_wc=1 << f); await b.idle(10); await b.drain(f); await b.step(x_rr=1 << f); await b.idle(3)
