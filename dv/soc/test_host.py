"""Host interface, V-70 to V-80 (Arch_input_DV file 05), against host datasheet v0.2. Every assertion is the
datasheet's behaviour; the ones G1 is known to miss are listed in dv/expected_g1.txt."""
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
    pad delay). Datasheet: about 3 clocks (50 ns)."""
    h = Host(top); await h.load(start=False, backdoor=True); h.speed(8)
    h.d.rd_words.value = Force(int("A5" * 64, 16)); top.miso_max.value = 0
    for _ in range(40): await h.read(RB, 2)
    ps = u(top.miso_max)
    top._log.info(f"RESULT longest SCK rise to MISO change: {ps / 1000:.1f} ns = {ps / 16666:.2f} clocks")
    assert ps < 3.05 * 16666, "more than 3 clocks"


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
    r = rng(order); h = Host(top, 15.0); await h.load(start=False, backdoor=True)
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
    assert u(d.u_ctrl.ctrl) & 0xFF == 0, "CTRL changed"


@cocotb.test()
async def v72_local_mux_write(top):
    """Short reproducer of DV-01: each local-mux word is written once, under halt."""
    h = Host(top, 15.0); await h.load(start=False, backdoor=True); st = stores(top)
    await h.write(0x8C8, [0xA500 + i for i in range(7)], 2); await h.write(0x8D0, [0x5A01, 0x3FFF], 2)
    got = [hex(u(st[0x8C8 + i])) for i in range(7)] + [hex(u(st[0x8D0 + i])) for i in range(2)]
    top._log.info(f"RESULT local mux words {got[:7]}, spill words {got[7:]}")
    assert got == [hex(0xA500 + i) for i in range(6)] + [hex(0xA506 & 0x3F), "0x5a01", "0x3fff"]


@cocotb.test()
async def v72_xbar_alias(top):
    """Short reproducer of DV-02: 0x840-0x87F are unmapped."""
    h = Host(top, 15.0); await h.load(start=False, backdoor=True); st = stores(top)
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
    got = await h.pop(8 + 4, 2)
    left = [x for x in await h.pop(4, 4) if x[0]]
    top._log.info(f"RESULT POP x = 12 returned {got}; port 4 afterwards {left}")
    assert not any(x[0] for x in got) and len(left) == 3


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
                     (0x901, 2), (0x907, 2), (0x908, 2), (0xA11, 2), (0xB42, 2), (0x8F0, 2)):
            allow = 0x200 <= a < 0x590 or 0x8F0 <= a < 0x8F4 or (bits == HALT if a < 0x100 else bits != 0)
            seen = []
            async def strobe():
                while True:
                    await FallingEdge(top.clk)
                    if u(h.d.q_wc) & 1: seen.append(1)
            t = cocotb.start_soon(strobe()) if a == 0x8F0 else None
            await h.write(a, 1, L); await h.clocks(4)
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
async def v80_state_after_load(top):
    await leftovers(top, False)


@cocotb.test()
async def v80_state_after_load_soft_reset(top):
    await leftovers(top, True)
