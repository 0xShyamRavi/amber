"""Host interface, V-70 to V-80 (Arch_input_DV file 05), against host datasheet v0.4. Every assertion is the
datasheet's behaviour; the ones this RTL is known to miss are listed in dv/known_failures.txt."""
import cocotb
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from host import CLR, CTRL, GUARD, HALT, Host, PINS, RB, RUN, SRST, rng, stores
from tfp_lib import u

# pushes entries 1, 2, 3 ... (data) with tag = slot 1 into FIFO F, one per 8 clocks, up to r1 == n
FEED = """.slot 1 prio=1 start=A
.cu r1 == {n}
.state A
  when cu -> nop -> D
  when TRUE -> add r1, #1 ; push {f} -> B
.state B
  when TRUE -> nop -> A
.state D
  when f7 -> nop
.slot 0 prio=1 start=I
.state I
  when f7 -> nop"""


class WeMonitor:
    """Config writes as they leave the host SPI."""
    def __init__(self, top):
        self.log, self.top = [], top
        cocotb.start_soon(self.run())

    async def run(self):
        d = self.top.dut
        while True:
            await RisingEdge(d.h_we)
            await Timer(1, "ns")
            self.log.append((u(d.h_addr), u(d.h_wdata)))


async def feed(top, h, fifo, n):
    """n entries into a pop-side FIFO by a running program; FIFOs 0-3 are committed under halt."""
    h.d.u_t.g_act.u_act.g_full.u_rf.g_s[1].g_r[1].q.value = 0         # r1 survives a reset (R-HOST-23)
    await h.load(FEED.format(f=fifo, n=n), backdoor=True)
    await h.clocks(12 * n + 60)
    if fifo < 4:
        await h.ctrl(GUARD | PINS | RUN | HALT); await h.clocks(20)
        await h.write(0x8F0, 1 << fifo, 2)
        await h.clocks(10)


@cocotb.test()
async def v70_write_lengths(top):
    r = rng("v70"); h = Host(top); mon = WeMonitor(top)
    await h.load(start=False, backdoor=True)
    for mhz in (1, 5, 10, 13.7, 15):
        h.speed(mhz); prev = u(h.d.h_wdata)
        for L in range(1, 9):
            h.jitter = r.choice([0, .5])
            n, a = r.randrange(1, 5), r.randrange(0xC00, 0xFF0)
            ws = [r.getrandbits(8 * L) for _ in range(n)]
            mon.log.clear(); await h.write(a, ws, L)
            keep = prev >> 8 * L << 8 * L              # bytes that are not sent keep their value
            assert mon.log == [(a + i, keep | w) for i, w in enumerate(ws)], (mhz, L, mon.log)
            prev = keep | ws[-1]


@cocotb.test()
async def v70_read(top):
    """READ, word lengths 1-8, address steps, all 8 words; other addresses read 0. At the rated 10 MHz."""
    r = rng("v70r"); h = Host(top); await h.load(start=False, backdoor=True)
    for mhz in (1, 4, 10):
        h.speed(mhz)
        for L in range(1, 9):
            v = r.getrandbits(512); h.d.rd_words.value = Force(v)
            w = lambda i: (v >> 64 * i & (1 << 8 * L) - 1) if 0 <= i < 8 else 0
            a, n = r.randrange(-2, 7), r.randrange(1, 4 if L > 4 else 6)
            got = await h.read(RB + a, n, L); got = [got] if n == 1 else got
            assert got == [w(a + i) for i in range(n)], (mhz, L, a, [hex(x) for x in got])
    h.d.rd_words.value = Force((1 << 512) - 1)
    for a in (0, 0xAA, 0x200, 0x800, CTRL, 0x91F, 0x928, 0xA00, 0xFFF):
        assert await h.read(a) == 0, hex(a)


@cocotb.test()
async def v70_miso_delay(top):
    """R-HOST-3: longest delay from an SCK rise to the MISO change, over random phases (RTL: no gate or
    pad delay). Datasheet v0.4: at most 4 clocks."""
    h = Host(top); await h.load(start=False, backdoor=True); h.speed(8)
    h.d.rd_words.value = Force(int("A5" * 64, 16)); top.miso_max.value = 0
    for _ in range(40): await h.read(RB, 2)
    ps = u(top.miso_max)
    top._log.info(f"RESULT longest SCK rise to MISO change: {ps / 1000:.1f} ns = {ps / 16666:.2f} clocks")
    assert ps < 4.05 * 16666, "more than 4 clocks"


@cocotb.test()
async def v70_unknown_ops(top):
    h = Host(top); await h.load(start=False, backdoor=True); mon = WeMonitor(top)
    before = u(h.d.u_spi.ovf)
    for op in (0, 7, 8, 9, 10, 11, 12, 13, 14, 15):
        rx = await h.frame([op << 4 | 3] + [0xFF] * 5)
        assert rx == [0] * 6, (op, rx)
    s = await h.status()
    assert not mon.log and s["overflow"] == before and s["mask"] == 0


@cocotb.test()
async def v71_abort(top):
    """CS_N rises after every possible number of bits of every op; then a normal frame works."""
    r = rng("v71"); h = Host(top, 15.0); mon = WeMonitor(top); d = h.d
    await h.load(start=False, backdoor=True)
    for op, body in ((1, [0x40 | 0, 1, 0x11, 0x22, 0x33, 0x44]), (2, [0x20, 1, 0, 0, 0]), (3, [5, 0x77, 0x78]),
                     (4, [0, 0, 0, 0]), (5, [0, 0, 0]), (6, [0x3C, 0xFF])):
        x = {1: 0xC, 2: 9}.get(op, 0)
        tx = [op << 4 | x] + body
        for nbits in range(8 * len(tx)):
            mon.log.clear(); used0 = u(d.u_pool.g_fifo[4].wr); mask0 = u(d.u_spi.mask)
            await h.frame(tx[:nbits // 8], 0) if not nbits % 8 else await partial(h, tx, nbits)
            full = nbits // 8
            assert len(mon.log) == (max(0, full - 3) // 2 if op == 1 else 0), (op, nbits, mon.log)
            await h.clocks(4)
            assert u(d.u_pool.g_fifo[4].wr) - used0 == (max(0, full - 2) if op == 3 else 0), (op, nbits)
            if op == 6 and full < 2: assert u(d.u_spi.mask) == mask0, nbits
            v = r.getrandbits(8); await h.irqctl(v, 0)
            assert (await h.status())["mask"] == v, f"frame after op {op} cut at bit {nbits}"


async def partial(h, tx, nbits):
    await h.begin()
    for b in tx[:nbits // 8]: await h.bits(b)
    await h.bits(tx[nbits // 8], nbits % 8)
    await h.end()


def summary(bad):
    return f"{len(bad)} words differ: " + " ".join(b.split(":")[0] for b in bad) + "; first: " + ", ".join(bad[:4])


async def address_map(top, ranges, order):
    """Write the ranges, then compare every storage word of the chip with the datasheet map."""
    r = rng(order); h = Host(top, 15.0); await h.load(start=False, backdoor=True); await h.hold()
    st, d = stores(top), h.d
    arr = d.u_t.g_fl.u_eng.u_mem.g_r48.u_rule.i_SRAM_1P_behavioral_bm_bist.memory
    want = {a: 0 for a in st}; rules = [0] * 256
    for i in range(213, 256): arr[i].value = 0
    for lo, hi, L in ranges:
        ws = [r.getrandbits(8 * L) | 1 for _ in range(lo, hi)]
        await h.write(lo, ws, L)
        for a, w in zip(range(lo, hi), ws):
            w |= (u(d.h_wdata) >> 8 * L << 8 * L)
            if a in want: want[a] = w & (1 << len(st[a])) - 1
            if a < 0x100: rules[a] = w & (1 << 48) - 1
    await h.clocks(4)
    bad = [f"{a:03x}: {u(s):x} expected {want[a]:x}" for a, s in st.items() if u(s) != want[a]]
    bad += [f"rule {i:02x}" for i in range(256) if u(arr[i]) != rules[i]]
    assert not bad, summary(bad)
    assert u(d.u_ctrl.ctrl) == GUARD | HALT, "CTRL changed"
    assert not await h.read(RB) >> 18 & 1, "guard error"


@cocotb.test()
async def v72_local_mux_write(top):
    """Short reproducer of DV-01: each local-mux word is written once, under halt."""
    h = Host(top, 15.0); await h.load(start=False, backdoor=True); await h.hold(); st = stores(top)
    await h.write(0x8C8, [0xA500 + i for i in range(7)], 2); await h.write(0x8D0, [0x5A01, 0x3FFF], 2)
    got = [hex(u(st[0x8C8 + i])) for i in range(7)] + [hex(u(st[0x8D0 + i])) for i in range(2)]
    top._log.info(f"RESULT local mux words {got[:7]}, spill words {got[7:]}")
    assert got == [hex(0xA500 + i) for i in range(6)] + [hex(0xA506 & 0x3F), "0x5a01", "0x3fff"]


@cocotb.test()
async def v72_xbar_alias(top):
    """Short reproducer of DV-02: 0x840-0x87F are unmapped."""
    h = Host(top, 15.0); await h.load(start=False, backdoor=True); await h.hold(); st = stores(top)
    await h.write(0x800, 7, 1); await h.write(0x840, 9, 1)
    top._log.info(f"RESULT column 0 select after writing 7 to 0x800 and 9 to 0x840: {u(st[0x800])}")
    assert u(st[0x800]) == 7


@cocotb.test()
async def v72_map_mapped_first(top):
    """Every address except CTRL. Mapped regions first, then everything the map leaves empty."""
    await address_map(top, [(0, 0x100, 6), (0x200, 0x400, 3), (0x480, 0x490, 2), (0x500, 0x501, 8), (0x580, 0x590, 1),
                            (0x800, 0x910, 2), (0xA00, 0xB60, 2), (0x100, 0x200, 6), (0x400, 0x480, 2), (0x490, 0x500, 1),
                            (0x501, 0x580, 1), (0x590, 0x800, 1), (0x911, 0xA00, 1), (0xB60, 0xE00, 1)], "a")


@cocotb.test()
async def v72_map_reverse(top):
    """The rest of the empty space first, then the mapped regions from the top down."""
    await address_map(top, [(0xE00, 0x1000, 2), (0xB00, 0xB60, 2), (0xA00, 0xB00, 2), (0x900, 0x910, 2), (0x8C0, 0x900, 2),
                            (0x880, 0x8C0, 2), (0x800, 0x880, 1), (0x580, 0x590, 1), (0x500, 0x501, 8), (0x480, 0x490, 2),
                            (0x380, 0x384, 1), (0x300, 0x308, 3), (0x200, 0x240, 1), (0, 0x100, 6)], "b")


@cocotb.test()
async def v74_push(top):
    r = rng("v74"); h = Host(top, 15.0); await h.load(start=False, backdoor=True); d = h.d
    for port in range(4):
        data = [r.randrange(256) for _ in range(64)]; tag = r.randrange(16)
        await h.push(port, tag, data)
        s = await h.status()
        # one entry sits in the head register, so 64 pushes leave one free place (see v9b)
        assert s["overflow"] == 0
        await h.push(port, tag, [1])
        s = await h.status(); assert s["full"] >> port & 1 and s["overflow"] == 0, s
        await h.push(port, 7, [0xAA]);                       # waits in the holding register
        assert (await h.status())["overflow"] == 0
        await h.push(port, 7, [0xBB]);                       # lost
        assert (await h.status())["overflow"] == 1 << port
        f, got = 4 + port, []
        for _ in range(66 * 4):                              # drain through the SerDes side strobe
            await FallingEdge(top.clk)
            if not u(d.q_empty) >> f & 1:
                got.append(u(d.u_pool.g_fifo[f].sk0)); d.q_pop.value = Force(1 << f)
            await FallingEdge(top.clk); d.q_pop.value = Release()
        assert got == [tag << 8 | x for x in data + [1]] + [0x7AA], (len(got), [hex(x) for x in got[-3:]])
        await h.irqctl(0, 0); assert (await h.status())["overflow"] == 0


async def pop_frames(top, fifo, port, n, per):
    h = Host(top); await feed(top, h, fifo, n); got = []
    for _ in range(3 * n):
        x = await h.pop(port, per)
        got += [e[1:] for e in x if e[0]]
        if not any(e[0] for e in x): break
    miss = [i for i in range(1, n + 1) if (1, i) not in got]
    top._log.info(f"RESULT FIFO {fifo}, {n} entries read in frames of {per}: {len(got)} received, missing {miss}")
    assert got == [(1, i) for i in range(1, n + 1)]


@cocotb.test()
async def v75_pop_until_empty(top):
    """Reading until valid = 0 loses nothing."""
    for port, fifo in enumerate((0, 1, 2, 3, 8, 9)):
        await pop_frames(top, fifo, port, 5, 7)


@cocotb.test()
async def v75_pop_fifo_10_11(top):
    """The same on FIFOs 10 and 11, which only the TIA may write (R-OP-1)."""
    await pop_frames(top, 10, 6, 5, 7)
    await pop_frames(top, 11, 7, 5, 7)


@cocotb.test()
async def v75_pop_exact_frames(top):
    await pop_frames(top, 8, 4, 12, 3)


@cocotb.test()
async def v75_pop_single(top):
    await pop_frames(top, 0, 0, 6, 1)


@cocotb.test()
async def v75_pop_invalid_port(top):
    h = Host(top); await feed(top, h, 8, 3)
    got = {x: await h.pop(x, 2) for x in range(8, 16)}
    left = [x for x in await h.pop(4, 4) if x[0]]
    top._log.info(f"RESULT POP x = 12 returned {got[12]}; port 4 afterwards {left}")
    assert not any(e[0] for g in got.values() for e in g) and len(left) == 3


@cocotb.test()
async def v76_push_invalid_port(top):
    for x in (4, 7, 9):
        h = Host(top, 15.0); await h.load(start=False, backdoor=True)
        await h.push(0, 1, [1]); await h.push(x, 1, [2, 3]); s = await h.status()
        await h.push(1, 1, [4, 5]); await h.clocks(10)
        n = [u(h.d.u_pool.g_fifo[4 + i].wr) for i in range(4)]
        top._log.info(f"RESULT push to x = {x}: entries in FIFOs 4-7 {n}, overflow {s['overflow']:08b}")
        assert n == [1, 2, 0, 0], "a push to a missing port disturbs valid pushes"
        assert s["overflow"] == (1 << x if x < 8 else 0)


@cocotb.test()
async def v77_halt(top):
    h = Host(top); d = h.d
    await h.load(".slot 0 prio=1 start=A\n.state A\n  when TRUE -> add r0, #1\n.slot 2 prio=1 start=A\n.state A\n  when TRUE -> add r0, #1", backdoor=True)
    fires = lambda: [u(d.t_fire) >> s & 1 for s in (0, 2)]
    await h.clocks(30); assert fires() == [1, 1]
    assert not await h.read(RB) >> 17 & 1, "quiesced without a request"
    await h.ctrl(GUARD | PINS | RUN | 1 << 4); await h.clocks(10)
    st = await h.read(RB)
    assert fires() == [0, 1] and st >> 9 & 15 == 1 and st >> 13 & 15 == 1 and st >> 17 & 1, hex(st)
    await h.ctrl(GUARD | PINS | RUN | HALT); await h.clocks(10)
    st = await h.read(RB); assert fires() == [0, 0] and st >> 9 & 0xFF == 0xFF
    await h.ctrl(GUARD | PINS | RUN); await h.clocks(10)
    assert fires() == [1, 1], "no resume"
    assert u(d.t_state) == 0


@cocotb.test()
async def v77_quiesced(top):
    """R-HOST-17: quiesced only while every requested slot has acknowledged; slots change state all the time."""
    r = rng("q"); h = Host(top, 15.0); c = h.d.u_ctrl
    hop = "\n".join(f".slot {s} prio={s} start=A\n.state A\n" + "  when f7 -> nop\n" * 3 + "  when TRUE -> nop -> B\n.state B\n"
                    + "  when f7 -> nop\n" * 3 + "  when TRUE -> nop -> A" for s in range(4))
    await h.load(hop, backdoor=True); bad, rises = [], [0]
    async def watch():
        pa = pr = 0; pq = 0
        while True:
            await FallingEdge(top.clk)
            q, a, req = u(c.quiesced), u(c.halt_ack), u(c.hreq)
            if q != int(pr != 0 and pa & pr == pr): bad.append((q, pa, pr))
            rises[0] += q & ~pq & 1; pa, pr, pq = a, req, q
    t = cocotb.start_soon(watch())
    for _ in range(60):
        await h.ctrl(GUARD | PINS | RUN | r.choice([HALT, r.randrange(1, 16) << 4])); await h.clocks(r.randrange(30))
        if r.random() < .6: await h.ctrl(GUARD | PINS | RUN); await h.clocks(r.randrange(12))
    t.cancel()
    assert not bad and rises[0] > 20, (bad[:3], rises)


@cocotb.test()
async def v77_guard(top):
    """R-HOST-19: the guard table while running, under a slot halt and under the global halt."""
    h = Host(top); st = None; bad = []
    for name, bits in (("running", 0), ("slot halt", 1 << 5), ("global halt", HALT)):
        await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", backdoor=True); st = stores(top)
        await h.ctrl(GUARD | PINS | RUN | bits); await h.clocks(10)
        arr = h.d.u_t.g_fl.u_eng.u_mem.g_r48.u_rule.i_SRAM_1P_behavioral_bm_bist.memory
        for a, L in ((0x90, 6), (0x20F, 1), (0x300, 3), (0x500, 8), (0x587, 1), (0x805, 1), (0x893, 2), (0x8C9, 2),
                     (0x901, 2), (0x906, 2), (0x907, 2), (0x908, 2), (0xA11, 2), (0xB42, 2), (0x8F0, 2)):
            allow = 0x200 <= a < 0x590 or 0x8F0 <= a < 0x8F4 or (bits == HALT if a < 0x100 else bits != 0)
            seen = []
            async def strobe():
                while True:
                    await FallingEdge(top.clk)
                    if u(h.d.q_wc) & 1: seen.append(1)
            t = cocotb.start_soon(strobe()) if a == 0x8F0 else None
            await h.write(a, 1, L); await h.clocks(4)
            if a != 0x8F0 and a >= 0x100 and a not in st: bad.append(f"{a:03x} does not exist"); continue
            done = bool(seen) if a == 0x8F0 else (u(arr[a]) if a < 0x100 else u(st[a])) & 1 == 1
            if t: t.cancel()
            err = await h.read(RB) >> 18 & 1
            if done != allow: bad.append(f"{name}: write to {a:03x} {'took effect' if done else 'was blocked'}")
            if not allow and not done and not err: bad.append(f"{name}: {a:03x} blocked without the error bit")
    top._log.info(f"RESULT guard: {bad}")
    assert not bad


@cocotb.test()
async def v77_reset_value(top):
    h = Host(top); await h.reset()
    st = await h.read(RB)
    top._log.info(f"RESULT CTRL after rst_n: {st & 0x1FF:03x}, pins enable {st >> 19 & 1}")
    assert st & 0xFFFFF == GUARD


@cocotb.test()
async def v77_soft_reset(top):
    """R-HOST-20: stopped after a soft reset, also when the same write sets run; other bits kept."""
    prog = ".slot 0 prio=1 start=A\n.state A\n  when TRUE -> add r0, #1"
    res = []
    for w in (GUARD | PINS | SRST | RUN, GUARD | PINS | SRST):
        h = Host(top); await h.load(prog, backdoor=True); await h.clocks(20)
        assert u(h.d.t_fire) & 1
        await h.ctrl(w); await h.clocks(60)
        st = await h.read(RB)
        res.append((u(h.d.t_fire) & 1, st & 1, st >> 8 & 1))
    top._log.info(f"RESULT (engine running, run bit, guard bit) after soft reset with run = 1 / 0 in the write: {res}")
    assert res == [(0, 0, 1)] * 2


@cocotb.test()
async def v78_interrupts(top):
    """Every source sets its bit and only then; mask only affects the output; clear by IRQCTL."""
    h = Host(top); d = h.d
    prog = """.slot 0 prio=1 start=A
.sig e = 47 event
.sig x = 0 event
.state A
  when ev:e -> nop ; cmd 31
  when ev:x -> nop"""
    # event select 0 = rise of pin row 0 (ui_in[3]); codec 0 in USB mode; timer 0 free running for the overflow
    await h.load(prog, {0x580: 0, 0x908: 1}, backdoor=True)
    await h.irqctl(0, 0xFF); await h.clocks(5)
    async def pend(clear=True):
        s = (await h.status())["pending"]
        if clear: await h.irqctl(0, 0xFF)
        return s
    assert await pend() == 0
    await h.inputs(1); assert await pend() == 0x84, "pin edge and doorbell"
    await h.inputs(0); assert await pend() == 0x80, "falling pin edge"
    top.uio_in.value = 1; await h.clocks(8); assert await pend() == 0xC0, "codec event (SE0 ends)"
    top.uio_in.value = 0; await h.clocks(8); assert await pend() == 0xC0
    await h.ctrl(GUARD | PINS | RUN | 1 << 5); await h.clocks(8); assert await pend() == 0x03, "halt"
    await h.ctrl(GUARD | PINS | RUN); await h.clocks(8); assert await pend() == 0
    await h.write(0x805, 0, 1); await h.clocks(4); assert await pend() == 0x08, "guard error"
    await h.ctrl(GUARD | PINS | RUN | 1 << 4); await h.clocks(8); await pend()
    for _ in range(2): await h.inputs(1); await h.inputs(0)
    p = await pend(); assert p == 0x90, f"event overflow {p:02x}"
    assert await h.read(RB + 1) >> 29 & 1
    await h.ctrl(GUARD | PINS | RUN | 1 << 4 | CLR); await h.clocks(4)
    assert not await h.read(RB + 1) >> 29 & 1, "CTRL bit 3"
    h.speed(15); await h.push(2, 0, [0] * 65); h.speed(10); await h.clocks(5)
    assert await pend() == 0x20, "FIFO full"
    assert await pend() == 0, "a level that stays high must not set the bit again"
    # mask
    await h.inputs(1)
    for m in (0, 0x7F, 0x80, 0xFF):
        await h.irqctl(m, 0); await h.clocks(6)
        p = (await h.status())["pending"]
        assert p >> 7 & 1 and u(d.irq) == int(p & m != 0), (hex(m), hex(p))
    await h.irqctl(0xFF, 0x7F); await h.clocks(4); assert u(d.irq), "cleared by a 0 bit"
    await h.irqctl(0xFF, 0xFF); await h.clocks(4); assert not u(d.irq)


@cocotb.test()
async def v78_interrupt_on_miso(top):
    """R-HOST-24: while CS_N is high MISO is the interrupt."""
    h = Host(top); await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", {0x580: 0}, backdoor=True)
    await h.irqctl(0x80, 0xFF); await h.clocks(8)
    assert str(top.uo_out.value)[0] == "0"
    await h.inputs(1); await h.clocks(4)
    assert str(top.uo_out.value)[0] == "1", "pending and unmasked, but MISO is 0"


@cocotb.test()
async def v80_load_and_run(top):
    """Section 8 through SPI only: random latch contents before, load, then a program that toggles pins."""
    h = Host(top, 15.0); r = rng("v80")
    await h.reset()
    for s in stores(top).values(): s.value = r.getrandbits(len(s))
    prog = """.slot 0 prio=3 start=A
.sig e = 47 event
.state A
  when ev:e -> nop ; cmd 2 -> B
.state B
  when ev:e -> nop ; cmd 17 -> A
.slot 3 prio=0 start=A
.sig g = 48 event
.state A
  when ev:g -> xor r0, #1 ; cmd 5"""
    await h.load(prog, {0x580: 0, 0x581: 13, 0x907: 1 << 2 | 1 << 5})     # rise and fall of ui_in[3]
    pins = []
    for i in range(6):
        await h.inputs(1); await h.clocks(4); await h.inputs(0); await h.clocks(4)
        pins.append(u(top.uo_out) >> 2 & 1)
    assert pins == [1, 0, 1, 0, 1, 0], pins
    assert u(top.uo_out) >> 5 & 1


async def leftovers(top, soft_reset):
    """Random 0/1 latch contents at power-up, complete load over SPI, then look before `run`."""
    r = rng("left"); h = Host(top, 15.0); d = h.d; seen = {}
    prog = ".slot 0 prio=1 start=A\n.state A\n  when ev:t0.ev0, ev:t3.ev0 -> nop\n  when ev:sd0.ev0, ev:sd1.ev0 -> nop"
    for _ in range(3):
        await h.reset()
        for s in stores(top).values(): s.value = r.getrandbits(len(s))
        await h.load(prog, {0xA91: 0x8000}, start=False)
        if soft_reset: await h.ctrl(GUARD | HALT | SRST)
        await h.clocks(40)
        w = lambda k, v: seen.setdefault(k, []).append(v)
        ev = u(d.u_t.ev_q)
        w("latched operator events", bin(ev & 0x7FFFFFFFF & u(d.u_t.g_ev.u_ev.g_mode.u_lm.m)).count("1"))
        w("event overflow", u(d.t_ovf)); w("interrupt pending", hex(u(d.u_spi.pend) & 0xFC))
        w("entries in FIFOs 0-3, 8, 9", [u(d.u_pool.g_fifo[f].wr) for f in (0, 1, 2, 3, 8, 9)])
    top._log.info(f"RESULT after a load{' and a soft reset' if soft_reset else ''}, 3 power-ups: {seen}")
    assert not any(seen["latched operator events"] + seen["event overflow"]) and not any(map(any, seen["entries in FIFOs 0-3, 8, 9"]))


@cocotb.test()
async def v80_state_after_load_soft_reset(top):
    await leftovers(top, True)


@cocotb.test()
async def v82_pop_while_filling(top):
    """Frames of 1 to 6 entries while the TIA fills the FIFO: no loss, no duplicate, right order."""
    r = rng("v82"); h = Host(top)
    for fifo, port in ((8, 4), (1, 1)):
        h.d.u_t.g_act.u_act.g_full.u_rf.g_s[1].g_r[1].q.value = 0
        await h.load(FEED.format(f=fifo, n=60), backdoor=True); got, idle = [], 0
        while idle < 3:
            if fifo < 4: await h.write(0x8F0, 1 << fifo, 2)
            e = [x[1:] for x in await h.pop(port, r.randrange(1, 7)) if x[0]]
            got += e; idle = 0 if e else idle + 1
        assert got == [(1, i) for i in range(1, 61)], (fifo, len(got), got)


@cocotb.test()
async def v82_pop_cut(top):
    """R-HOST-13: a frame cut after any bit removes exactly the entries whose tag byte was sent completely."""
    h = Host(top); await feed(top, h, 8, 60); f = h.d.u_pool.g_fifo[8]; gone = 0; bad = []
    for nbits in range(56):
        await partial(h, [0x44] + [0] * 6, nbits); await h.clocks(12)
        gone += max(0, (nbits // 8 - 1) // 2)
        head = u(f.sk0) & 255
        if head != gone + 1: bad.append((nbits, head - 1 - gone)); gone = head - 1
    top._log.info(f"RESULT (cut after bit, extra entries removed): {bad}")
    assert not bad


@cocotb.test()
async def v84_push_invalid_while_held(top):
    """R-HOST-11: pushes to x = 4-15 while a valid entry waits in the holding register."""
    h = Host(top, 15.0); await h.load(start=False, backdoor=True); d = h.d
    await h.push(0, 2, list(range(65))); await h.push(0, 3, [0xEE])           # FIFO 4 full, 0xEE waits
    want = 0
    for x in range(4, 16):
        await h.push(x, 1, [x, x])
        want |= 1 << x if x < 8 else 0
        o = (await h.status())["overflow"]; assert o == want, (x, bin(o), bin(want))
    got = []
    for _ in range(67 * 4):
        await FallingEdge(top.clk)
        if not u(d.q_empty) >> 4 & 1: got.append(u(d.u_pool.g_fifo[4].sk0)); d.q_pop.value = Force(1 << 4)
        await FallingEdge(top.clk); d.q_pop.value = Release()
    assert got == [2 << 8 | i for i in range(65)] + [0x3EE], got[-3:]
    await h.push(1, 5, [9]); await h.clocks(10); assert u(d.u_pool.g_fifo[5].sk0) == 0x509


@cocotb.test()
async def v85_miso_interrupt(top):
    """R-HOST-24: latency at most 4 clocks, data undisturbed, first byte of every frame 0, 0 after reset."""
    r = rng("v85"); h = Host(top); d = h.d
    await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", backdoor=True); miso = lambda: str(top.uo_out.value)[0]
    assert miso() == "0"
    d.irq_src.value = Force(0); await h.clocks(3); await h.irqctl(0xFF, 0xFF); worst = {}
    async def until(v, what):
        n = 0
        while miso() != v:
            await RisingEdge(top.clk); await Timer(1, "ns"); n += 1
            assert n < 12, what
        worst[what] = max(worst.get(what, 0), n)
    for mhz in (1, 5, 10):
        h.speed(mhz)
        for _ in range(12):
            bit = r.randrange(8); mask = r.choice([0xFF, 1 << bit, 0xFF & ~(1 << bit)]); on = mask >> bit & 1
            await h.irqctl(mask, 0xFF); await h.clocks(5); assert miso() == "0"
            await FallingEdge(top.clk); d.irq_src.value = Force(1 << bit)
            await RisingEdge(top.clk); await Timer(1, "ns")             # the source's own flop
            if on: await until("1", "pending bit set")
            else: await h.clocks(8); assert miso() == "0", "masked"
            v = r.getrandbits(64); d.rd_words.value = Force(v)
            async def noise():
                while True: await h.clocks(r.randrange(1, 9)); d.irq_src.value = Force(r.getrandbits(8))
            t = cocotb.start_soon(noise())
            rx = await h.frame([0x20 | RB >> 8, RB & 255, 7, 0] + [0] * 8)
            t.cancel(); d.rd_words.value = Release()
            assert rx[0] == 0, f"first byte {rx[0]:02x} at {mhz} MHz"
            assert int.from_bytes(bytes(rx[4:]), "little") == v
            d.irq_src.value = Force(0); await h.clocks(3); await h.irqctl(0xFF)
            await Timer(r.randrange(1, 16667), "ps"); h.cs = 0; h.drive(); await h.clocks(8); assert miso() == "0"
            h.cs = 1; h.drive(); await until("1", "CS_N rise")
            await h.clocks(6)
    top._log.info(f"RESULT worst latency in clocks: {worst}")
    assert max(worst.values()) <= 4


@cocotb.test()
async def v86_soft_reset_keeps_bits(top):
    """R-HOST-20: only bits 0 and 1 change; the TIA starts again only with a new write of run."""
    r = rng("v86"); h = Host(top, 15.0); prog = ".slot 0 prio=1 start=A\n.state A\n  when TRUE -> add r0, #1"
    for _ in range(12):
        await h.load(prog, backdoor=True); await h.clocks(10); assert u(h.d.t_fire) & 1
        w = r.getrandbits(8) << 2 & 0x3F4
        await h.ctrl(w | SRST | r.getrandbits(1)); await h.clocks(40)
        st = await h.read(RB)
        assert st & 0x1FF == w & 0x1FF and st >> 19 & 1 == w >> 9 and not u(h.d.t_fire), (hex(w), hex(st))
        await h.ctrl(GUARD | PINS); await h.clocks(20); assert not u(h.d.t_fire)
        await h.ctrl(GUARD | PINS | RUN); await h.clocks(20); assert u(h.d.t_fire) & 1


@cocotb.test()
async def v87_strobes_while_running(top):
    """The host's commit, drop, release and rewind strobes work while the chip runs; every blocked region flags."""
    h = Host(top); await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", backdoor=True); seen = set()
    async def watch():
        while True:
            await FallingEdge(top.clk)
            for n in ("q_wc", "q_wd", "q_rr", "q_rw"):
                if u(getattr(h.d, n)): seen.add((n, u(getattr(h.d, n)) & 15))
    t = cocotb.start_soon(watch())
    for i in range(4): await h.write(0x8F0 + i, 1 << i, 2)
    t.cancel(); assert len(seen) == 4, seen
    assert not await h.read(RB) >> 18 & 1
    await guard_flags(top, (0, 0xFF, 0x110, 0x5A0, 0x7FF, 0x880, 0x8E0, 0x8EF, 0x8F4, 0x8FF, 0x908, 0xA00, 0xB5F))


async def guard_flags(top, addresses):
    h, silent = Host(top, 15.0), []
    for a in addresses:
        await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", backdoor=True)
        await h.write(a, 0, 6 if a < 0x100 else 2)
        if not await h.read(RB) >> 18 & 1: silent.append(hex(a))
    assert not silent, f"blocked while running, but no guard error: {silent}"


@cocotb.test()
async def v82_pop_arrival_during_read(top):
    """Entries that arrive at any moment while an empty FIFO is being read: none is lost."""
    r = rng("v82a"); h = Host(top); done = []
    h.d.u_t.g_act.u_act.g_full.u_rf.g_s[0].g_r[1].q.value = 0
    await h.load(".slot 0 prio=1 start=A\n.sig e = 47 event\n.state A\n  when ev:e -> add r1, #1 ; push 8", {0x580: 0}, backdoor=True)
    async def source():
        for _ in range(60):
            h.pins ^= 1; h.drive(); await h.clocks(r.randrange(20, 60))
            h.pins ^= 1; h.drive(); await h.clocks(r.randrange(20, 400))
        done.append(1)
    cocotb.start_soon(source()); got, empties = [], 0
    while True:
        last = bool(done)
        e = await h.pop(4, r.randrange(1, 6))
        got += [x[2] for x in e if x[0]]; empties += sum(not x[0] for x in e)
        if last and not e[0][0]: break
    assert empties > 40 and got == list(range(1, 61)), (empties, got)


async def both_push(top):
    """Host and TIA push FIFO 4, sometimes in the same clock. Returns the data of both, as stored."""
    h = Host(top, 15.0, jitter=.5); d = h.d; got = []; hits, nr = [0], [0]
    d.u_t.g_act.u_act.g_full.u_rf.g_s[1].g_r[1].q.value = 0
    await h.load(FEED.format(f=4, n=250), backdoor=True)
    async def refused():
        while True:
            await RisingEdge(top.clk)                                     # values just before the edge
            nr[0] += u(d.f_push) >> 4 & 1 and not u(d.q_pr) >> 4 & 1
    async def drain():
        while True:
            await FallingEdge(top.clk)
            hits[0] += u(d.f_push) >> 4 & 1 and u(d.h_push) & 1
            if not u(d.q_empty) >> 4 & 1: got.append(u(d.u_pool.g_fifo[4].sk0)); d.q_pop.value = Force(1 << 4)
            await FallingEdge(top.clk); d.q_pop.value = Release()
            hits[0] += u(d.f_push) >> 4 & 1 and u(d.h_push) & 1
    t, t2 = cocotb.start_soon(drain()), cocotb.start_soon(refused())
    for i in range(0, 48, 8): await h.push(0, 9, list(range(i, i + 8)))
    await h.clocks(900); t.cancel(); t2.cancel(); d.q_pop.value = Release()
    host, tia = [x & 255 for x in got if x >> 8 == 9], [x & 255 for x in got if x >> 8 == 1]
    top._log.info(f"RESULT {hits[0]} clocks with both pushing; host entries {len(host)} of 48, TIA entries {len(tia)} of 250, TIA pushes refused by the pool {nr[0]}")
    assert hits[0] > 2, "no collision: the test proves nothing"
    return host, tia


@cocotb.test()
async def v91_host_entries(top):
    """R-FIX-10: every host entry arrives."""
    assert (await both_push(top))[0] == list(range(48))


@cocotb.test()
async def v91_tia_entries(top):
    """R-PUSH: every TIA entry arrives."""
    assert (await both_push(top))[1] == list(range(1, 251))


@cocotb.test()
async def v88_load_sequence(top):
    """Host datasheet section 8, steps 1 to 8, with random power-up contents and a pin that idles high:
    nothing from before the start is left, and the first real edge fires the rule once (R-FIX-13)."""
    r = rng("v88"); h = Host(top, 15.0); d = h.d; res = []
    prog = """.slot 0 prio=1 start=A
.sig e = 47 event
.state A
  when ev:e -> add r1, #1
  when ev:t0.ev0, ev:t3.ev0 -> nop"""
    for _ in range(1):
        d.u_t.g_act.u_act.g_full.u_rf.g_s[0].g_r[1].q.value = 0; h.pins = 1; h.drive(); await h.reset()
        for s in stores(top).values(): s.value = r.getrandbits(len(s))
        await h.load(prog, {0x580: 0})
        await h.clocks(20); r1 = lambda: u(d.u_t.g_act.u_act.g_full.u_rf.g_s[0].g_r[1].q); st = await h.status()
        res.append(dict(false_fires=r1(), overflow=u(d.t_ovf), pending=hex(st["pending"]), nonempty=st["nonempty"] & 0x3F))
        before = r1(); await h.inputs(0); await h.inputs(1); res[-1]["real_edge_fires"] = r1() - before
    top._log.info(f"RESULT after the load sequence: {res}")
    assert res == [dict(false_fires=0, overflow=0, pending="0x0", nonempty=0, real_edge_fires=1)]


@cocotb.test()
async def v95_interrupt_set_wins(top):
    """R-HOST-25, all 8 sources: only a rise before the clock of the clear may be cleared."""
    h = Host(top, 15.0); d = h.d; await h.load(start=False, backdoor=True); lost, seen = [], set()
    for src in range(8):
        a, m = 1 << src, 1 << (src + 1) % 8                 # m is pending beforehand and marks the clear
        for n in range(9):
            d.irq_src.value = Force(0); await h.clocks(3); d.irq_src.value = Force(m); await h.clocks(3)
            await h.begin(); await h.bits(0x60); await h.bits(0); await h.bits(0xFF, 7); t = {}
            async def rise():
                await h.clocks(n); await FallingEdge(top.clk); d.irq_src.value = Force(m | a)
            async def watch():                              # sampled 2 ns after the forces change
                for k in range(16):
                    await FallingEdge(top.clk); await Timer(2, "ns")
                    if "clear" not in t and not u(d.u_spi.pend) & m: t["clear"] = k
                    if "src" not in t and u(d.irq_src) & a: t["src"] = k + 1      # acts at the next edge
            cocotb.start_soon(rise()); w = cocotb.start_soon(watch()); await h.bits(0x80, 1); await h.end(); await w
            o = t["src"] - t["clear"]; seen.add(o)
            if bool(u(d.u_spi.pend) & a) != (o >= 0): lost.append((src, o))
    top._log.info(f"RESULT offsets tried {sorted(seen)}; wrong (source, offset from the clear): {sorted(set(lost))}")
    assert {-1, 0, 1} <= seen and not lost


@cocotb.test()
async def v98_start_with_active_inputs(top):
    """Steps 4 to 8 with inputs that idle high, codecs in USB and Ethernet mode and random timer settings:
    in the clock after the start no event from before it is left. All 32 event-select sources."""
    r = rng("v98"); h = Host(top, 15.0); d = h.d; res, entries, empty = {}, [], []; latched = (1 << 63) - (1 << 47) | (1 << 35) - 1
    for c0, c1 in ((0, 0), (1, 5), (2, 2)):                 # off; USB full and low speed; Ethernet
        for half in (0, 16):
            cfg = {0x580 + p: p + half for p in range(16)} | {0x908: c0, 0x909: c1}
            cfg |= {a: r.getrandbits(16) for a in range(0xA00, 0xA60)}
            await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", cfg, start=False, backdoor=True)
            await h.hold(); await h.write(0x500, latched, 8)
            h.pins = 31; h.drive(); top.uio_in.value = 0xF9 if c0 == 1 else 0xFF; await h.clocks(6)
            out = {}
            async def watch():
                while True:
                    await FallingEdge(top.clk)
                    if not u(d.rst_n_s): out["reset"] = [u(d.u_pool.g_fifo[f].wr) for f in (0, 1, 2, 3, 8, 9)]
                    if u(d.t_start):
                        out["before"] = bin(u(d.u_t.ev_q) & latched).count("1"); out["fifo"] = [u(d.u_pool.g_fifo[f].wr) for f in (0, 1, 2, 3, 8, 9)]; keep = u(d.f_ev_in)
                        await FallingEdge(top.clk); await Timer(1, "ns")
                        out["old"] = u(d.u_t.ev_q) & latched & ~keep; out["ovf"] = u(d.t_ovf); return
            w = cocotb.start_soon(watch()); await h.start(); await w
            entries.append(out["fifo"]); empty.append(out["reset"])
            res[c0, half] = (out["before"], bin(out["old"]).count("1"), out["ovf"])
            # operators run between steps 4 and 7, so "full", "overflow" and the FIFOs may be active again: logged only
            assert (await h.status())["pending"] & 0x03 == 0
    top._log.info(f"RESULT (codec mode, first source): (events before the start, old events left after it, overflow): {res}")
    top._log.info(f"RESULT write pointers of FIFOs 0-3, 8, 9 at the end of the soft reset {empty}, at the start {entries}")
    assert all(b for b, _, _ in res.values()), "no event before the start: the test proves nothing"
    assert not any(x or o for _, x, o in res.values())


@cocotb.test()
async def v99_start_gate(top):
    """R-FIX-14 (DV-07): from a reset to the TIA start, operators neither fill nor empty FIFOs. S0 receives from
    ui_in[3], S1 sends FIFO 5, T0 captures edges of ui_in[3]; all run from the prescaler or freely."""
    r = rng("v99"); h = Host(top, 15.0); d = h.d; bad = []
    wr = lambda f: u(d.u_pool.g_fifo[f].wr)
    # local mux j = 5k + 1 (SerDes tick) = 1: prescaler tick; j = 1 and 6, 3 bits each
    sel = 1 << 3 | 1 << 18
    cfg = {0xA60: 7, 0xA70: 0x07, 0xA80: 0x47, 0xA02: 5 | 3 << 3 | 1 << 10, 0x800 + 19 + 6: 0, 0x800 + 19: 0,
           0x8C8: sel & 0xFFFF, 0x8C9: sel >> 16}
    sent = []
    async def line():                                       # what S1 sends: dout with its bit strobe
        bits = []
        while True:
            await FallingEdge(top.clk)
            if not u(d.rst_n_s): bits.clear(); sent.clear()
            elif u(d.g_s[1].u.sout) >> 1 & 1:
                bits.append(u(d.g_s[1].u.sout) & 1)
                if len(bits) == 8: sent.append(sum(b << i for i, b in enumerate(bits))); bits.clear()
    async def toggle():
        while True: await h.clocks(r.randrange(20, 120)); h.pins ^= 1; h.drive()
    async def grows(what, f=0):
        a = wr(f); await h.clocks(260)
        if wr(f) == a: bad.append(f"FIFO {f} no longer filled: {what}")
    for _ in range(3):
        await h.load(".slot 0 prio=1 start=A\n.state A\n  when f7 -> nop", cfg, start=False, backdoor=True)
        jobs = [cocotb.start_soon(line()), cocotb.start_soon(toggle())]
        await h.hold(); await h.ctrl(GUARD | HALT | SRST); await h.clocks(16); await h.irqctl(0, 0xFF)
        data = [r.randrange(256) for _ in range(6)]; await h.push(1, 0, data)
        flags = await h.read(RB + 2) >> 36 & 0xFFF; at = {}
        async def start_state():
            while not u(d.t_start): await FallingEdge(top.clk)
            at.update(fifos=[wr(f) for f in (0, 1, 2, 3, 8, 9)], sent=len(sent))
        w = cocotb.start_soon(start_state()); await h.ctrl(GUARD | PINS | RUN); await w
        if any(at["fifos"]) or at["sent"] or flags: bad.append(f"at the start: entries in FIFOs 0-3, 8, 9 {at['fifos']}, bytes already sent {at['sent']}, drop flags {flags:03x}")
        await h.clocks(900)
        if sent != data: bad.append(f"sent {sent}, queued {data}")
        await grows("running"); await grows("running", 8)
        for bits, what in ((RUN | HALT, "global halt"), (RUN | 16, "slot halt"), (0, "run = 0"), (HALT, "halt with run = 0")):
            await h.ctrl(GUARD | PINS | bits); await grows(what)
        await h.ctrl(GUARD | HALT | SRST); await h.clocks(600)
        if wr(0) or wr(8): bad.append(f"after a soft reset: FIFO 0 has {wr(0)}, FIFO 8 has {wr(8)} entries")
        for j in jobs: j.cancel()
    top._log.info(f"RESULT {len(bad)} deviations in 3 rounds; first: {bad[:2]}")
    assert not bad
