"""SerDes at unit level: V-51 to V-54, V-100 and the cases of architect file 11. The bench builds the bits on the wire
itself from operators datasheet v0.10 section 4 (`Cfg.wire`, `Cfg.frame`); the model is used only in `lockstep_serdes`."""
import os, random
import cocotb
from cocotb.triggers import Timer
from amber2.ops.operators import SerDes as Model
from tfp_lib import u

SEED = int(os.environ.get("SEED", 1))
rng = lambda n: random.Random(f"{SEED}.{n}")
DOUT, BSTB, ACT, EV0, EV1, TAKE, PUSH, LOST = (1 << i for i in range(8))


class Cfg:
    def __init__(self, **k):
        self.__dict__.update(dict(L=8, msb=0, dir=0, hb=0, em=0, npre=0, preval=0, nsuf=0, sufval=1, pmode=0, start=0, abort=0, rearm=0, tagm=0, nw=0), **k)

    def words(self):
        return [self.L - 1 | self.msb << 5 | self.dir << 6 | self.hb << 7 | self.em << 8,
                self.npre | self.preval << 4 | self.nsuf << 5 | self.sufval << 9 | self.pmode << 10,
                self.start | self.abort << 2 | self.rearm << 4 | self.tagm << 5, self.nw]

    def __repr__(self): return " ".join(f"{k}={v}" for k, v in self.__dict__.items())

    def wire(self, w):
        """Data bits in the order on the wire."""
        return [w >> (self.L - 1 - i if self.msb else i) & 1 for i in range(self.L)]

    def entries(self, w):
        """FIFO data of a word: one entry up to 12 bits, else 8-bit pieces in wire order, the last right-aligned."""
        if self.L <= 12: return [w]
        b = self.wire(w); out = []
        for i in range(0, self.L, 8):
            p = b[i:i + 8]; out.append(sum(x << (len(p) - 1 - k if self.msb else k) for k, x in enumerate(p)))
        return out

    def parity(self, w): return {1: bin(w).count("1") & 1, 2: ~bin(w).count("1") & 1, 3: 1, 4: 0}[self.pmode]

    def frame(self, w):
        """One tuple per tick: (kind, value, last tick of its bit). kind: p, d, y (parity), s."""
        two = [0, 1] if self.hb else [1]
        f = [("p", self.preval, 1)] * self.npre + [("d", b, e) for b in self.wire(w) for e in two]
        if self.pmode: f += [("y", self.parity(w), e) for e in two]
        return f + [("s", self.sufval, 1)] * self.nsuf


def rand_cfg(r, **k):
    c = Cfg(L=r.choice([r.randrange(1, 13), r.randrange(1, 33), 8]), msb=r.randrange(2), hb=int(r.random() < .3), npre=r.choice([0, 0, 1, 2, r.randrange(16)]),
            preval=r.randrange(2), nsuf=r.choice([0, 1, 2, r.randrange(16)]), sufval=r.randrange(2), pmode=r.choice([0, 0, 1, 2, 3, 4]))
    c.__dict__.update(k); return c


class B:
    def __init__(self, dut):
        self.d, self.v, self.t = dut, {}, 0
        for n in ("clk", "rst_n", "we", "addr", "wdata", "in", "tx_word", "tx_valid", "rx_gone", "rx_en"): self.set(**{n: 0})
        self.set(rx_en=1); self.q, self.stale, self.gap, self.busy = [], 0, 0, 0; self.delay = lambda: 0
        self.log = []

    def set(self, **k):
        for n, v in k.items():
            if self.v.get(n) != v: getattr(self.d, n).value = v; self.v[n] = v

    async def clock(self, din=0, tick=0, ctl=0, **k):
        """One clock. q: entries for the transmit FIFO, popped by tx_take, the next one valid `gap` clocks later.
        A received entry is taken `delay()` clocks after it shows."""
        val = bool(self.q) and self.stale == 0
        self.set(**{"clk": 0, "in": ctl << 2 | tick << 1 | din}, tx_valid=int(val), tx_word=self.q[0] if val else 0xFFF, **k)
        await Timer(5, "ns")
        o = u(self.d.o); e = None
        if o & PUSH:
            if self.busy == 0:
                e = u(self.d.rx_entry); self.set(rx_gone=1); await Timer(1, "ps"); o = u(self.d.o); self.busy = max(0, self.delay())
            else: self.busy -= 1; self.set(rx_gone=0)
        else: self.set(rx_gone=0)
        self.set(clk=1); await Timer(5, "ns")
        self.stale = max(0, self.stale - 1)
        if o & TAKE:
            assert val, "tx_take without a valid entry"
            self.q.pop(0); self.stale = self.gap
        self.t += 1; self.log.append((o, e, val)); return o

    async def raw(self, **k):
        self.set(clk=0, **k); await Timer(5, "ns"); self.set(clk=1); await Timer(5, "ns")

    async def setup(self, c):
        """Configuration under reset, then a clean start."""
        self.set(rst_n=0, rx_gone=0, tx_valid=0, **{"in": 0}); self.q, self.stale, self.busy = [], 0, 0
        w = c.words()
        for a in (1, 2, 3, 0):
            await self.raw(we=1, addr=a, wdata=w[a]); await self.raw(we=0)
        await self.raw(); self.set(rst_n=1)
        self.log = []; self.t = 0


def ticks(r, n, em=0, lo=4):
    """Clocks with a tick, at least `lo` apart, and the input level that makes them in edge mode em."""
    at, t = [], r.randrange(3, 8)
    sp = r.choice([lo, lo + 1, lo + 5]); jit = r.choice([0, 3])
    for _ in range(n): at.append(t); t += sp + (r.randrange(jit + 1) if jit else 0)
    lv, x, s = [], 0, set(at)
    for t in range(at[-1] + 12):
        if em == 0: x = int(t in s)
        elif em == 3: x ^= t in s
        elif em == 1: x = 1 if t in s else 0 if t + 2 in s or t + 1 in s else x
        elif em == 2: x = 0 if t in s else 1 if t + 2 in s or t + 1 in s else x
        lv.append(int(x))
    return s, lv


def cmp(c, name, got, want):
    for t, (g, w) in enumerate(zip(got, want)):
        assert w is None or g == w, f"{name} clock {t}: {g}, expected {w}. {c}"


async def tx_case(b, c, r, nwords=4, late=False, ctl=lambda t: 0, ctl_go=None, strobe=True):
    """Sends words and compares dout, active, ev0, ev1 in every clock with the frame built here."""
    ws = [r.getrandbits(c.L) for _ in range(nwords)]
    junk = (lambda e, last: e | (r.randrange(16) << 8 if c.L <= 8 or c.L > 12 else r.randrange(16) << c.L & 0xFFF))
    es = [junk(e, 0) for w in ws for e in c.entries(w)]
    b.gap = 2; await b.setup(c)        # the pool: next head 3 clocks after a pop
    n = sum(len(c.frame(w)) for w in ws) + 12 + (40 if late else 0) + (60 if c.start == 3 else 0)
    own = c.L in (1, 17, 25) and not c.nsuf and not c.pmode and not c.hb      # the frame ends with its own last fetch
    at, lv = ticks(r, n, c.em, 5 if own else 4); N = len(lv)
    arr = sorted(r.randrange(N // 2) for _ in es) if late else [0] * len(es)
    if late and c.L > 12: arr = [arr[i - i % len(c.entries(0))] for i in range(len(es))]        # a word arrives as a whole
    es = list(es); k = 0
    for t in range(N):
        while k < len(es) and arr[k] <= t: b.q.append(es[k]); k += 1
        await b.clock(tick=lv[t], ctl=ctl(t))
    # expected
    lvl, fr, wi, cnt = c.sufval, [], 0, 0; d, a, e0, bs = [], [], [], []; ne0 = 0
    nxt = {}
    for t in range(N):
        d.append(lvl if t > 1 else None); a.append(int(bool(fr))); e0.append(ne0); bs.append(nxt.pop(t, 0)); ne0 = 0
        val = b.log[t][2] and wi < len(ws); go = True if ctl_go is None else ctl_go(t)
        if fr:
            if t in at:
                kind, v, last = fr.pop(0); lvl = v
                if kind == "d" and last: nxt[t + 1] = 1
                if not fr:
                    ne0 = int(cnt == c.nw); cnt = 0 if ne0 else cnt + 1
                    if val and c.start != 3: fr = c.frame(ws[wi]); wi += 1
        else:
            if t in at: lvl = c.sufval
            if val and go: fr = c.frame(ws[wi]); wi += 1
    g = [x[0] for x in b.log]
    if own:
        # accepted (architect file 15): the frame ends with its last fetch, active may drop for some clocks before the next word
        for t in range(2, N): a[t] = None if a[t] and any(t - k in at for k in range(1, 5)) else a[t]
    cmp(c, "dout", [x & 1 for x in g], d); cmp(c, "active", [x >> 2 & 1 for x in g], a)
    cmp(c, "ev0", [x >> 3 & 1 for x in g], e0); cmp(c, "ev1", [x >> 4 & 1 for x in g], [0] * N)
    if strobe: cmp(c, "bstb", [x >> 1 & 1 for x in g], bs)
    assert sum(x >> 1 & 1 for x in g) == wi * c.L, "one strobe per data bit"
    assert wi == nwords and not b.q, f"{wi} of {nwords} words sent. {c}"


@cocotb.test()
async def v51_tx_frames(dut):
    """Every length 1 to 32 in both bit orders, with and without half bits, random framing, all tick edge modes."""
    b, r = B(dut), rng("tx")
    for L in range(1, 33):
        for msb in (0, 1):
            for hb in (0, 1): await tx_case(b, rand_cfg(r, L=L, msb=msb, hb=hb, dir=1, em=r.randrange(4), nw=r.choice([0, 0, 1, 2])), r)


@cocotb.test()
async def v51_tx_framing(dut):
    """Prefix and suffix 0 to 15, all parity settings; words that arrive late: idle in between, no extra strobe."""
    b, r = B(dut), rng("txf")
    for k in range(16):
        for pm in range(5): await tx_case(b, rand_cfg(r, dir=1, npre=k, nsuf=15 - k, pmode=pm), r, 3)
        for _ in range(4): await tx_case(b, rand_cfg(r, dir=1), r, 5, late=True)


@cocotb.test()
async def v51_tx_half_bit_strobe(dut):
    """Datasheet 4.6: with hb, bstb follows the second tick of a data bit, and dout still holds that bit."""
    b, r = B(dut), rng("hb"); c = Cfg(L=8, dir=1, hb=1, npre=2, nsuf=2); await b.setup(c)
    at, lv = ticks(r, 40); b.q = [0xA5]
    for t in range(len(lv)): await b.clock(tick=lv[t])
    k = sorted(x for x in at); st = [t for t, x in enumerate(b.log) if x[0] & BSTB]
    launch = [k[2 + 2 * i] + 1 for i in range(8)]; second = [k[3 + 2 * i] + 1 for i in range(8)]
    dut._log.info(f"RESULT bstb comes after the {'first' if st == launch else 'second' if st == second else '?'} half of each bit")
    assert st == second and [b.log[t][0] & 1 for t in st] == [0xA5 >> i & 1 for i in range(8)]


@cocotb.test()
async def v52_tx_start_modes(dut):
    """start 1, 2: a burst per ctl edge, and only then. start 3: frames begin only while ctl is high, a running frame ends."""
    b, r = B(dut), rng("txs")
    for st in (1, 2):
        for _ in range(12):
            c = rand_cfg(r, dir=1, start=st, L=r.choice([5, 8, 11, 16])); c1 = [r.randrange(20, 50)]; idle = st == 2
            await tx_case(b, c, r, 3, ctl=lambda t: int((t >= c1[0]) ^ idle), ctl_go=lambda t: t == c1[0])
    for _ in range(20):
        c = rand_cfg(r, dir=1, start=3, L=r.choice([5, 8, 11, 16])); pat = []
        while len(pat) < 6000: pat += [len(pat) and pat[-1] ^ 1] * r.randrange(1, 60)
        await tx_case(b, c, r, 3, ctl=lambda t: pat[t] if t < 160 else 1, ctl_go=lambda t: pat[t] if t < 160 else 1)
    # a start edge with nothing to send reports ev1 (underrun); a word that comes later waits for the next edge
    c = Cfg(dir=1, start=1); await b.setup(c)
    for t in range(60): await b.clock(tick=t % 5 == 0, ctl=int(10 <= t < 20)); (t == 30) and b.q.append(0x55)
    g = [x[0] for x in b.log]; assert [t for t, x in enumerate(g) if x & EV1] == [11] and not any(x & (ACT | TAKE) for x in g)


@cocotb.test()
async def v52_back_to_back_pool_timing(dut):
    """start 0, no framing, all words waiting, FIFO timing of an idle pool (next head 3 clocks after a pop): the words follow
    with no gap (datasheet 4.3, 4.4), one tick every 4 clocks and slower. 17 and 25 bits need 5 clocks; at 4 only bits and order
    are required."""
    b, r = B(dut), rng("b2b"); bad = {}
    for sp in (4, 5, 6):
        for L in range(1, 33):
            c = Cfg(L=L, dir=1, sufval=1, msb=1); ws = [r.getrandbits(L) for _ in range(5)]; await b.setup(c); b.gap = 2
            b.q = [e for w in ws for e in c.entries(w)]; bits = sum((c.wire(w) for w in ws), [])
            for t in range(10 + sp * (len(bits) + 6)): await b.clock(tick=int(t >= 8 and t % sp == 0))
            st = [t for t, x in enumerate(b.log) if x[0] & BSTB]; val = [b.log[t][0] & 1 for t in st]
            assert val == bits, (sp, L, "bits or order wrong")
            if any(y - x != sp for x, y in zip(st, st[1:])): bad.setdefault(sp, []).append(L)
    dut._log.info(f"RESULT idle ticks between words, clocks per tick: word lengths {bad}")
    assert not set(bad.pop(4, [])) - {17, 25} and not bad


@cocotb.test()
async def v52_start_tick(dut):
    """A tick in the clock of the start belongs to the time before the frame: ctl edge and word start, RX and TX."""
    b = B(dut)
    for off in range(-2, 3):
        for st in (1, 2):
            c = Cfg(L=4, dir=1, start=st, sufval=1); await b.setup(c); b.q = [0x0]
            for t in range(60): await b.clock(tick=t % 6 == 0, ctl=int((t >= 18 + off) ^ (st == 2)))
            fall = [x[0] & 1 for x in b.log].index(0); assert fall == (25 if off >= 0 else 19), (off, st, fall)
            c = Cfg(L=4, start=st); await b.setup(c); b.delay = lambda: 0      # RX: din = 1 only at the tick at t = 18
            for t in range(60): await b.clock(din=int(t == 18), tick=t % 6 == 0, ctl=int((t >= 18 + off) ^ (st == 2)))
            e = [x[1] for x in b.log if x[1] is not None][0]; assert e == (0x800 if off >= 0 else 0x801), (off, st, hex(e))


async def rx_case(b, c, r, nwords=4, err=0.0, garbage=True):
    """Builds the line tick by tick, random between the sample points, and checks entries, tags, ev0, ev1, bstb."""
    line, exp, strobes, first, cnt = [], [], [], 1, 0        # line: value at each tick
    e0t, e1t = [], []; pre = 0
    if c.start == 3: line += [c.sufval] * r.randrange(0, 4)
    for _ in range(nwords):
        if c.start == 3:
            if c.npre >= 2 and r.random() < .3:              # a glitch shorter than the prefix: no word, no event
                line += [c.preval] * r.randrange(1, c.npre) + [c.sufval]
            first = 1
        w = r.getrandbits(c.L); f = c.frame(w); perr = ferr = 0; sampled = []
        if c.rearm and c.nsuf: f = f[:len(f) - c.nsuf + 1]
        done = 0
        for kind, v, last in f:
            if kind in "dy" and not last: v = r.randrange(2)            # first half bit: not sampled
            elif kind == "y" and r.random() < err: v ^= 1; perr = 1
            elif kind == "s" and r.random() < err: v ^= 1; ferr = 1
            line.append(v)
            if kind == "d" and last:
                strobes.append(len(line) - 1); done += 1
                if c.L > 12 and done % 8 == 0 and done < c.L: exp.append((len(line) - 1, c.entries(w)[done // 8 - 1]))
        end = len(line) - 1
        if c.L > 12: tag = 8
        elif c.L > 8: tag = w >> 8
        elif c.tagm == 1: tag = w & 15 if first else 0
        else: tag = first << 3 | perr << 1 | ferr
        exp.append((end, tag << 8 | c.entries(w)[-1] & 255)); first = 0
        if cnt == c.nw: e0t.append(end); cnt = 0
        else: cnt += 1
        if perr or ferr: e1t.append(end)
        if c.start == 3: line += [c.sufval] * r.randrange(1 if ferr or not c.nsuf else 0, 4)
    at, lv = ticks(r, len(line), c.em); at = sorted(at); await b.setup(c); b.delay = lambda: r.randrange(3)
    val = dict(zip(at, line)); go = at[0] - 1
    ctl = lambda t: 0 if c.start in (0, 3) else int((t >= go) ^ (c.start == 2))
    for t in range(at[-1] + 1): await b.clock(din=val[t] if t in val else r.randrange(2) if garbage else c.sufval, tick=lv[t], ctl=ctl(t))
    for t in range(8): await b.clock(ctl=ctl(10 ** 9), tick=lv[at[-1]] if c.em else 0)
    g = [x[0] for x in b.log]; T = lambda l: [at[i] + 1 for i in l]
    got = [x[1] for x in b.log if x[1] is not None]
    assert got == [e for _, e in exp], f"entries {[hex(x) for x in got]}, expected {[hex(e) for _, e in exp]}. {c}"
    p = [t for t, x in enumerate(b.log) if x[0] & PUSH and (t == 0 or not b.log[t - 1][0] & PUSH or b.log[t - 1][1] is not None)]
    assert p == T([i for i, _ in exp]), f"entry times {p}, expected {T([i for i, _ in exp])}. {c}"
    for bit, l, n in ((EV0, e0t, "ev0"), (EV1, e1t, "ev1"), (BSTB, strobes, "bstb")):
        s = [t for t, x in enumerate(g) if x & bit]; assert s == T(l), f"{n} at {s}, expected {T(l)}. {c}"
    assert not any(x & LOST for x in g)
    return len(e1t)


@cocotb.test()
async def v51_rx_frames(dut):
    """Every length in both bit orders, with and without half bits; ctl-started and continuous."""
    b, r = B(dut), rng("rx")
    for L in range(1, 33):
        for msb in (0, 1):
            for hb in (0, 1): await rx_case(b, rand_cfg(r, L=L, msb=msb, hb=hb, start=r.randrange(3), em=r.randrange(4), nw=r.choice([0, 0, 1, 3]), tagm=r.randrange(2)), r)


@cocotb.test()
async def v53_rx_errors_and_tags(dut):
    """Parity and suffix errors in the tag and on ev1, in all start modes; errors on words that give no ev0 as well."""
    b, r = B(dut), rng("rxe"); n = 0
    for k in range(110):
        st = k % 4; c = rand_cfg(r, start=st, tagm=r.choice([0, 0, 1]), nw=r.choice([0, 2]), rearm=r.randrange(2))
        if st == 3: c.preval, c.npre = 1 - c.sufval, max(1, c.npre)
        n += await rx_case(b, c, r, 5, err=.12)
    dut._log.info(f"RESULT {n} words with an error"); assert n > 60


@cocotb.test()
async def v52_rx_uart(dut):
    """start 3: start bit, false start without any event, early re-arm. 16-bit words too."""
    b, r = B(dut), rng("uart")
    for k in range(80):
        s = r.randrange(2)
        await rx_case(b, rand_cfg(r, start=3, L=r.choice([5, 7, 8, 9, 16]), sufval=s, preval=1 - s, npre=r.choice([1, 2, 3, 15]), nsuf=r.choice([1, 2, 3]), rearm=r.randrange(2)), r, 5)


@cocotb.test()
async def v52_abort_rx(dut):
    """RX start 2, abort 1 (chip select): ctl rises at every clock of a transfer, then falls again. The partial word is
    discarded, complete words and complete entries stay, the new transfer starts at the first bit with the first tag."""
    b, r = B(dut), rng("abrx"); edge = []
    for L in (8, 5, 12, 20):
        for msb in (0, 1):
            c = Cfg(L=L, msb=msb, start=2, abort=1); w1, w2, w3 = (r.getrandbits(L) for _ in range(3)); bits = c.wire(w1) + c.wire(w2)
            for ab in range(12, 12 + 4 * 2 * L + 4, 1 if L < 12 else 3):
                await b.setup(c); b.delay = lambda: 0; again = ab + 9
                line = {12 + 4 * i: v for i, v in enumerate(bits)}; line2 = {again + 2 + 4 * i: v for i, v in enumerate(c.wire(w3))}
                for t in range(again + 4 * L + 10):
                    src = line if t <= ab else line2
                    await b.clock(din=src.get(t, r.randrange(2)), tick=int(t in src), ctl=int(t < 8 or ab <= t < again))
                got = [x[1] for x in b.log if x[1] is not None]; exp = []; tag = 8 if L <= 8 else 0
                for i, w in enumerate((w1, w2)):
                    for k, e in enumerate(c.entries(w)):
                        end = 12 + 4 * (i * L + min(L, 8 * (k + 1) if L > 12 else L) - 1); lst = k == len(c.entries(w)) - 1
                        if end == ab: edge.append(len([x for x in got]) )
                        if end < ab: exp.append((8 if L > 12 and lst else 0 if L > 8 else 8 * (i == 0)) << 8 | e)
                new = [((8 if k == len(c.entries(w3)) - 1 else 0) if L > 12 else 8 if L <= 8 else 0) << 8 | e for k, e in enumerate(c.entries(w3))]
                ok = got == exp + new or (any(12 + 4 * (j + 1) - 4 == ab for j in range(2 * L)) and got[-len(new):] == new and got[:len(exp)] == exp and len(got) <= len(exp) + len(new) + 1)
                assert ok, (L, msb, ab, [hex(x) for x in got], [hex(x) for x in exp + new])
                assert not any(x[0] & EV1 for x in b.log)


@cocotb.test()
async def v52_abort_rx_states(dut):
    """Abort at every clock of a frame with prefix, half bits, parity and suffix; then a clean new start."""
    b, r = B(dut), rng("abst")
    for kw in (dict(npre=3, preval=0, nsuf=2, pmode=1), dict(hb=1, npre=2, preval=1, nsuf=3, pmode=2, sufval=0), dict(L=16, npre=1, preval=0, nsuf=1, pmode=4)):
        for st, abm in ((2, 1), (1, 2)):
            c = Cfg(**{"L": 6, **kw, "start": st, "abort": abm}); w, w2 = r.getrandbits(c.L), r.getrandbits(c.L); f, f2 = c.frame(w), c.frame(w2)
            for ab in range(11, 12 + 4 * len(f)):
                await b.setup(c); b.delay = lambda: 0; again = ab + 7
                la = {12 + 4 * i: x[1] for i, x in enumerate(f)}; lb = {again + 3 + 4 * i: x[1] for i, x in enumerate(f2)}
                for t in range(again + 4 * len(f2) + 12):
                    src = la if t <= ab else lb; on = 8 <= t < ab or t >= again
                    await b.clock(din=src.get(t, r.randrange(2)), tick=int(t in src), ctl=int(on == (st == 1)))
                got = [x[1] for x in b.log if x[1] is not None]; end = 12 + 4 * (len(f) - 1)
                new = [e | ((8 if k == len(c.entries(w2)) - 1 else 0) if c.L > 12 else 8) << 8 for k, e in enumerate(c.entries(w2))]
                old = [e | ((8 if k == len(c.entries(w)) - 1 else 0) if c.L > 12 else 8) << 8 for k, e in enumerate(c.entries(w))]
                part = [e for k, e in enumerate(old[:-1]) if 12 + 4 * (c.npre + 8 * (k + 1) - 1) < ab]
                ok = [part + new] + ([part + new, old + new] if ab == end else [])
                if ab > end: ok = [old + new]
                if c.L > 12 and any(12 + 4 * (c.npre + 8 * (k + 1) - 1) == ab for k in range(len(old) - 1)): ok.append(part + [old[len(part)]] + new)
                assert got in ok, (c, ab, [hex(x) for x in got], [hex(x) for x in ok[0]]); assert not any(x[0] & EV1 for x in b.log)


@cocotb.test()
async def v52_abort_tx(dut):
    """TX start 1, abort 2, at every clock: the line goes to sufval in the next clock, the word is lost, the next start sends
    the next word from its first bit. The word counter restarts."""
    b, r = B(dut), rng("abtx")
    for L, pm, ns, npre in ((8, 1, 2, 1), (5, 0, 0, 0), (12, 0, 1, 0)):
        c = Cfg(L=L, dir=1, start=1, abort=2, pmode=pm, nsuf=ns, npre=npre, sufval=1, nw=1); f = len(c.frame(0))
        for ab in range(12, 14 + 4 * f):
            w = [r.getrandbits(L) for _ in range(3)]; await b.setup(c); b.q = [w[0]]; again = ab + 10; n = again + 4 * f * 2 + 20
            for t in range(n):
                if t == ab + 3: b.q = [w[1], w[2]]
                await b.clock(tick=int(t >= 10 and t % 4 == 2), ctl=int(8 <= t < ab or t >= again))
            g = [x[0] for x in b.log]; full = 10 + 4 * (f - 1)
            idle = ab + 1 if ab <= full else full + 5           # aborted, or after the frame: at the next tick
            assert all(x & 1 for x in g[idle:again]) and not any(x & ACT for x in g[ab + 1:again]), (L, ab)
            tk = [t for t in range(again + 1, n) if t % 4 == 2]; want = c.frame(w[1]) + c.frame(w[2])
            assert [g[t + 1] & 1 for t in tk[:len(want)]] == [v for _, v, _ in want], (L, ab)
            ev = [t for t, x in enumerate(g) if x & EV0]; assert ev == [tk[len(want) - 1] + 1], (L, ab, ev)


@cocotb.test()
async def v53_overrun(dut):
    """The previous word is still waiting when the next one is complete: the new one is lost and reported on ev1; the
    waiting one is unchanged. Taken in that very clock: no loss. Before the start (rx_en = 0) nothing is stored."""
    b = B(dut)
    for L in (3, 8, 11):
        for wait in range(4 * L - 3, 4 * L + 4):
            c = Cfg(L=L); await b.setup(c); b.busy = 0; got = []; g = []; m = (1 << L) - 1
            words = [0x5A5 & m, 0x33C & m, 0x7E1 & m]; bits = sum((c.wire(w) for w in words), []); shown = None
            for t in range(12 * L + 20):
                k = t // 4; tk = t % 4 == 3 and k < len(bits)
                b.busy = 99
                o = await b.clock(din=bits[k] if tk else 0, tick=int(tk), rx_gone=0)
                g.append(o)
                if o & PUSH and shown is None: shown = t; break
            # the first entry shows now; hold it for `wait` more clocks
            for t2 in range(t + 1, 12 * L + 20):
                k = t2 // 4; tk = t2 % 4 == 3 and k < len(bits); take = t2 - shown == wait
                if take: b.busy = 0
                elif t2 - shown < wait: b.busy = 99
                else: b.busy = 0
                g.append(await b.clock(din=bits[k] if tk else 0, tick=int(tk)))
            got = [x[1] & m if L > 8 else x[1] & 255 for x in b.log if x[1] is not None]
            late = wait > 4 * L - 1
            assert got == ([words[0], words[2]] if late else words), (L, wait, got, words)
            assert sum(bool(x & EV1) for x in g) == late == sum(bool(x & LOST) for x in g), (L, wait)
    c = Cfg(L=8); await b.setup(c); b.set(rx_en=0)
    for t in range(200): o = await b.clock(din=1, tick=1); assert not o & PUSH
    b.set(rx_en=1)


@cocotb.test()
async def v53_underrun_long(dut):
    """Words of 13 to 32 bits whose 2nd, 3rd or 4th entry is missing when its first bit is due: the frame ends, the line
    goes to sufval, ev1. The entry that comes later starts a new word. An entry that is just in time is used."""
    b = B(dut)
    for L in (13, 16, 24, 25, 32):
        ne = (L + 7) // 8
        for miss in range(1, ne):
            for sv in (0, 1):
                c = Cfg(L=L, dir=1, sufval=sv); await b.setup(c); b.gap = 0; b.q = [0x55 if sv else 0xAA] * miss
                due = 5 * 8 * miss + 5 * 2
                for t in range(due + 60): await b.clock(tick=int(t >= 10 and t % 5 == 0))
                g = [x[0] for x in b.log]; ev = [t for t, x in enumerate(g) if x & EV1]
                assert ev == [due + 1] and all(x & 1 == sv for x in g[due + 1:]) and not any(x & (ACT | EV0) for x in g[due + 1:]), (L, miss, ev, due)
                await b.setup(c); b.q = [0x55] * miss                                    # just in time
                for t in range(due + 5 * L + 20):
                    if t == due: b.q += [0x55] * (ne - miss)
                    await b.clock(tick=int(t >= 10 and t % 5 == 0))
                assert not any(x[0] & EV1 for x in b.log) and sum(bool(x[0] & EV0) for x in b.log) == 1 and not b.q, (L, miss)


@cocotb.test()
async def v53_protocol_settings(dut):
    """The settings of architect file 15 for SPI and I2C, one tick every 4 clocks at the fastest."""
    b, r = B(dut), rng("proto"); n = 0
    for _ in range(15):
        await tx_case(b, Cfg(L=8, msb=1, dir=1), r, 6)
        for em in (1, 2): await rx_case(b, Cfg(L=8, msb=1, start=2, abort=1, em=em), r, 6)
        await tx_case(b, Cfg(L=9, msb=0, dir=1, em=1), r, 5)
        c = Cfg(L=8, msb=1, nsuf=1, sufval=0, start=1, abort=2)                # I2C: the suffix is the ACK bit, 1 = NACK
        n += await rx_case(b, c, r, 6, err=.4)                                 # checks ev0, ev1 in one clock and tag bit 0
    assert n > 15


@cocotb.test()
async def v54_word_counter(dut):
    """ev0 on every N-th word, N = 1, 2, 3, 255, 256; every word is stored; the count restarts at a start edge, an abort
    and a write to word 0."""
    b = B(dut)
    for N in (1, 2, 3, 255, 256):
        c = Cfg(L=1, nw=N - 1); await b.setup(c); b.delay = lambda: 0; n = 2 * N + 3
        for t in range(4 * n + 6): await b.clock(din=1, tick=int(t % 4 == 1 and t // 4 < n))
        ev = [(t - 2) // 4 + 1 for t, x in enumerate(b.log) if x[0] & EV0]
        assert ev == [N, 2 * N] + [3 * N] * (N <= 3 and 3 * N <= n) + [k for k in range(4 * N, n + 1, N)], (N, ev)
        assert sum(x[1] is not None for x in b.log) == n
    for ab in range(8, 30):                                          # continuous reception with abort: 5 words after it
        c = Cfg(L=1, nw=4, abort=1); await b.setup(c)
        for t in range(90): await b.clock(tick=int(t % 4 == 2 and (t < ab or t > ab + 2)), ctl=int(t >= ab))
        n0 = sum(1 for t in range(ab) if t % 4 == 2); af = [t for t in range(ab + 3, 90) if t % 4 == 2]
        ev = [t for t, x in enumerate(b.log) if x[0] & EV0]; assert ev[:n0 // 5 + 1][-1] == af[4] + 1, (ab, n0, ev)
    for what in ("start", "abort", "write"):
        c = Cfg(L=1, nw=4, start=1, abort=2 if what == "abort" else 0); await b.setup(c); wrds = 0
        for t in range(130):
            ctl = int(4 <= t < 16 or t >= 20)                       # 3 words, then the restart, then more
            tk = t % 4 == 2 and (t < 16 or t > 24)
            if what == "write" and t == 17: b.set(we=1, addr=0, wdata=c.words()[0])
            if what == "write" and t == 18: b.set(we=0)
            await b.clock(din=0, tick=int(tk), ctl=ctl)
        ev = [t for t, x in enumerate(b.log) if x[0] & EV0]; assert ev[0] == 26 + 4 * 4 + 1, (what, ev[:3])


@cocotb.test()
async def v100_idle_level(dut):
    """R-SD-IDLE: with the tick stopped, dout = sufval within 2 clocks of a reset and of a write to word 0. After a frame the
    last bit stays until the next tick."""
    b = B(dut)
    for sv in (0, 1):
        for old in (0, 1):
            await b.setup(Cfg(dir=1, sufval=old)); c = Cfg(dir=1, sufval=sv); w = c.words()
            b.q = [0xFF * (1 - sv)]
            for t in range(25): await b.clock(tick=t % 3 == 0)          # in the middle of a frame
            for a in (1, 2, 3): await b.clock(we=1, addr=a, wdata=w[a]); await b.clock(we=0)
            b.q = []; await b.clock(we=1, addr=0, wdata=w[0]); b.log = []; await b.clock(we=0)
            for _ in range(8): await b.clock()
            assert all(x[0] & 1 == sv for x in b.log[2:]), ("write", sv, old, [x[0] & 1 for x in b.log])
            b.set(rst_n=0); await b.clock(); b.set(rst_n=1); b.log = []
            for _ in range(8): await b.clock()
            assert all(x[0] & 1 == sv for x in b.log[2:]), ("reset", sv, old, [x[0] & 1 for x in b.log])
        c = Cfg(L=4, dir=1, sufval=sv); await b.setup(c); b.q = [15 * (1 - sv)]
        for t in range(80): await b.clock(tick=int(t in (10, 15, 20, 25, 60)))
        assert [t for t, x in enumerate(b.log) if x[0] & 1 != sv and t > 1] == list(range(11, 61)), "the last bit ends at the next tick"


@cocotb.test()
async def lockstep_serdes(dut):
    """Random settings and inputs against the model. Ticks at least 4 clocks apart, as the late pop needs (design file 08)."""
    b, r = B(dut), rng("ls"); n = 0

    class Q:
        def __init__(s): s.l = []
        def count(s): return int(bool(s.l))                 # the word behind a pop that is on its way counts as available
        def pop(s): return s.l.pop(0)
    for k in range(int(os.environ.get("CASES", 250))):
        c = rand_cfg(r, dir=r.randrange(2), start=r.randrange(4), abort=r.choice([0, 0, r.randrange(4)]), rearm=r.randrange(2), tagm=r.randrange(2), em=r.randrange(4), nw=r.choice([0, 1, 4]))
        b.gap = 0; await b.setup(c); m = Model("s"); q = Q(); m.tx_src = q
        for a, w in enumerate(c.words()): m.w[a] = w
        m.reset(); at, lv = ticks(r, 90, c.em); pd, pc, pq = r.choice([.1, .5]), r.choice([0, .01, .05]), r.choice([.02, .2]); din = ctl = 0; wait = r.choice([0, 3, 40])
        b.busy = 99
        for t in range(len(lv)):
            if r.random() < pd: din ^= 1
            if r.random() < pc: ctl ^= 1
            if r.random() < pq and len(b.q) < 6: e = r.randrange(4096); b.q.append(e); q.l.append(e)
            b.busy = 0 if m.rx_pending and r.randrange(wait + 1) == 0 else 99
            want = m.ev1 << 4 | m.ev0 << 3 | m.bstb << 1 | m.dout; pend = list(m.rx_pending); taken = b.busy == 0 and bool(pend)
            o = await b.clock(din=din, tick=lv[t], ctl=ctl); n += 1
            assert o & (EV1 | EV0 | BSTB) | (o & 1 if c.dir and t > 1 else m.dout) == want, f"case {k} clock {t}: {o:08b}, model ev1 ev0 - bstb dout {want:05b}. {c}"
            assert bool(o & PUSH) == bool(pend) and (not taken or b.log[-1][1] == pend[0]), f"case {k} clock {t}: entry {b.log[-1][1]}, model {pend}. {c}"
            if taken: m.take()
            m.clock(din, lv[t], ctl)
    dut._log.info(f"RESULT {n} clocks compared")
