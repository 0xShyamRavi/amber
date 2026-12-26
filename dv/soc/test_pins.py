"""Pin layer, against pins datasheet v0.3: V-79, V-81, latencies, modes, codecs, set/clear."""
import cocotb
from cocotb.handle import Force, Release
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from host import GUARD, HALT, Host, PINS, RUN, SRST, rng, stores
from tfp_lib import u

CELL = {**{f"ui{i + 3}": i for i in range(5)}, **{f"uo{i}": 5 + i for i in range(7)}, **{f"uio{i}": 12 + i for i in range(8)}}


def cells(**v):
    w = {0x900 + i: 0 for i in range(5)}
    for n, x in v.items(): c = CELL[n]; w[0x900 + c // 4] |= x << 4 * (c % 4)
    return w


async def up(top, cfg):
    h = Host(top); await h.load(cfg=cfg, start=False, backdoor=True); await h.ctrl(GUARD | HALT | PINS)
    await FallingEdge(top.clk)
    return h


@cocotb.test()
async def v79_pads_after_reset(top):
    """Pads from power-up to the first config write, with random latch contents (H2)."""
    r = rng("v79"); h = Host(top); st = stores(top); drv = []
    for _ in range(40):
        top.rst_n.value = 0; await h.clocks(3)
        for s in st.values(): s.value = r.getrandbits(len(s))
        assert u(top.uio_oe) == 0, "driven inside reset"
        top.rst_n.value = 1; oe = uo = 0
        for _ in range(60):
            await FallingEdge(top.clk)
            for ch, sig in (("oe", top.uio_oe), ("uo", top.uo_out)):
                v = int("".join(c if c in "01" else "0" for c in str(sig.value)), 2)
                if ch == "oe": oe |= v
                else: uo |= v & 0x7F
        drv.append((bin(oe).count("1"), bin(uo).count("1")))
    n = sum(a > 0 for a, _ in drv)
    top._log.info(f"RESULT power-ups with a driven uio pin: {n} of {len(drv)}; pins driven on average {sum(a for a, _ in drv) / len(drv):.1f} of 8")
    assert n == 0 and not any(b for _, b in drv)


async def latency(top, cell, drive, sig, flen):
    """Clocks from a pad change (just after a falling clock edge) to the level."""
    h = await up(top, cells(**{cell: flen}))
    out = []
    for v in (1, 0):
        drive(h, v); n = 0
        while u(sig()) != v:
            await RisingEdge(top.clk); await Timer(1, "ns"); n += 1
            assert n < 20
        out.append(n); await h.clocks(5); await FallingEdge(top.clk)
    return h, out


def pad(top, name):
    if name.startswith("uio"):
        k = int(name[3:])
        return (lambda h, v: setattr(top.uio_in, "value", v << k)), (lambda: top.dut.p_lvl[5 + k])
    k = int(name[2:]) - 3
    def f(h, v): h.pins = v << k; h.drive()
    return f, (lambda: top.dut.p_lvl[k])


@cocotb.test()
async def v81_filter(top):
    """Pulses of 1 to 6 clocks on an input and a bidirectional pin, flen 0-3: passed only if at least
    flen + 1 samples long; the level follows after 3 + flen clocks."""
    res = {}
    for name in ("ui4", "uio6"):
        drive, sig = pad(top, name)
        for flen in range(4):
            h, lat = await latency(top, name, drive, sig, flen)
            passed = []
            for w in range(1, 7):
                await FallingEdge(top.clk); drive(h, 1); seen = 0
                for i in range(20):
                    await FallingEdge(top.clk)
                    if i == w - 1: drive(h, 0)
                    seen |= u(sig())
                if seen: passed.append(w)
            res[name, flen] = (min(passed), lat)
    top._log.info("RESULT shortest pulse that passes, [rise, fall] latency: " + ", ".join(f"{k[0]} flen {k[1]}: {v[0]}, {v[1]}" for k, v in res.items()))
    assert all(v == (k[1] + 1, [3 + k[1]] * 2) for k, v in res.items())


@cocotb.test()
async def input_invert_and_raw(top):
    h = await up(top, cells(ui3=4, ui5=4)); d = top.dut; r = rng("inv")
    for _ in range(30):
        p, q = r.getrandbits(5), r.getrandbits(8)
        h.pins = p; h.drive(); top.uio_in.value = q; await h.clocks(5); await FallingEdge(top.clk)
        assert u(d.p_lvl) == (p ^ 0b00101) | q << 5 and u(d.p_rb) == p | q << 5


@cocotb.test()
async def output_modes(top):
    """All 8 bidirectional pins in all four modes, all outputs with and without inverter."""
    r = rng("modes"); d = top.dut
    for it in range(24):
        mode, inv = [r.randrange(4) for _ in range(8)], [r.getrandbits(1) for _ in range(7)]
        h = await up(top, cells(**{f"uio{k}": m << 2 for k, m in enumerate(mode)}, **{f"uo{k}": v << 2 for k, v in enumerate(inv)}))
        for _ in range(8):
            x = r.getrandbits(19); d.xo.value = Force(x); await h.clocks(4); await FallingEdge(top.clk)
            for k in range(7): assert u(top.uo_out) >> k & 1 == (x >> k & 1) ^ inv[k]
            for k in range(8):
                val, oe = x >> 7 + k & 1, x >> 15 + k % 4 & 1
                want = [(0, None), (1, val), (oe, val), (1 - val, 0)][mode[k]]
                got = u(top.uio_oe) >> k & 1, u(top.uio_out) >> k & 1
                if mode[k] == 3: assert got[1] == 0, "open drain must keep OUT at 0"
                assert got[0] == want[0] and (not want[0] or got[1] == want[1]), (k, mode[k], val, oe, got)
        d.xo.value = Release()


@cocotb.test()
async def output_latency(top):
    """Section 3 (v0.5): column to pad 1 clock on uo[6:0] and uio[7:4], 2 clocks on uio[3:0]."""
    h = await up(top, cells(**{f"uio{k}": 1 << 2 for k in range(8)})); d = top.dut
    d.xo.value = Force(0); await h.clocks(5); await FallingEdge(top.clk)
    d.xo.value = Force(0x7FFF); lat = {}
    for n in range(1, 6):
        await RisingEdge(top.clk); await Timer(1, "ns")
        v = u(top.uo_out) & 0x7F | u(top.uio_out) << 7
        for p in range(15):
            if v >> p & 1: lat.setdefault(p, n)
    d.xo.value = Release()
    top._log.info(f"RESULT column to pad, clocks: uo {[lat[p] for p in range(7)]}, uio {[lat[7 + k] for k in range(8)]}")
    assert lat == {p: 2 if 7 <= p < 11 else 1 for p in range(15)}


@cocotb.test()
async def set_clear(top):
    """Command lines p and 15 + p, on every pin; clear wins when both come in one clock."""
    h = await up(top, {**cells(**{f"uio{k}": 1 << 2 for k in range(8)}), 0x907: 0x7FFF}); d = top.dut; r = rng("sc")
    want = 0
    for _ in range(200):
        s, c = r.getrandbits(15), r.getrandbits(15)
        await FallingEdge(top.clk); d.f_cmd.value = Force(s | c << 15)
        await FallingEdge(top.clk); d.f_cmd.value = Force(0); await h.clocks(4); await FallingEdge(top.clk)
        want = (want | s) & ~c
        assert u(top.uo_out) & 0x7F | u(top.uio_out) << 7 == want
    d.f_cmd.value = Release()


@cocotb.test()
async def codec_usb(top):
    r = rng("usb"); d = top.dut
    for ls in (0, 1):
        for i in (0, 1):
            h = await up(top, {**cells(**{f"uio{2 * i + k}": 2 << 2 for k in (0, 1)}), 0x908 + i: 1 | ls << 2})
            for _ in range(24):
                dp, dm = r.getrandbits(1), r.getrandbits(1)
                top.uio_in.value = (dp | dm << 1) << 2 * i; await h.clocks(5); await FallingEdge(top.clk)
                j = (dm and not dp) if ls else (dp and not dm)
                row = u(d.p_lvl) >> 5 + 2 * i & 3
                assert row == int(j) | (not dp and not dm) << 1, (ls, dp, dm, row)
                td, se0, en = (r.getrandbits(1) for _ in range(3))
                d.xo.value = Force(td << 7 + 2 * i | se0 << 8 + 2 * i | en << 15 + 2 * i); await h.clocks(5); await FallingEdge(top.clk)
                oe, out = u(top.uio_oe) >> 2 * i & 3, u(top.uio_out) >> 2 * i & 3
                assert oe == 3 * en and (not en or out == (0 if se0 else 1 << (td ^ ls ^ 1))), (ls, td, se0, en, oe, out)
            d.xo.value = Release()


@cocotb.test()
async def codec_ethernet(top):
    r = rng("eth"); d = top.dut
    for i in (0, 1):
        h = await up(top, {**cells(**{f"uio{2 * i + k}": 2 << 2 for k in (0, 1)}), 0x908 + i: 2})
        rdp = 0
        for _ in range(24):
            td, en, rd = (r.getrandbits(1) for _ in range(3))
            d.xo.value = Force(td << 7 + 2 * i | en << 15 + 2 * i); h.pins = rd << i; h.drive()
            ev = 0
            for _ in range(6): await FallingEdge(top.clk); ev += u(d.c_ev) >> 3 * i + 2 & 1
            await FallingEdge(top.clk)
            assert u(d.p_lvl) >> 5 + 2 * i & 1 == rd and ev == (rd ^ rdp); rdp = rd
            oe, out = u(top.uio_oe) >> 2 * i & 3, u(top.uio_out) >> 2 * i & 3
            assert out == ((1 if td else 2) if en else 0) and oe == 3, (td, en, oe, out)
        d.xo.value = Release()


@cocotb.test()
async def v94_se1_event(top):
    """R-FIX-11: one pulse per SE1, however long; SE0 rise and fall keep one pulse each. Both codecs."""
    h = await up(top, {0x908: 1, 0x909: 5}); d = top.dut; bad = []
    top.uio_in.value = 5; await h.clocks(8)                              # leave SE0 before counting
    for i in (0, 1):
        for n in (1, 2, 3, 7, 12, 50):
            cnt = [0, 0, 0]
            for level, hold in ((1, 8), (3, n), (1, 8), (3, n), (0, 6), (1, 8)):          # J or K, SE1, SE1, SE0
                top.uio_in.value = level << 2 * i | 1 << 2 * (1 - i)
                for _ in range(hold):
                    await FallingEdge(top.clk)
                    for k in range(3): cnt[k] += u(d.c_ev) >> 3 * i + k & 1
            if cnt != [1, 1, 2]: bad.append((i, n, cnt))
    top._log.info(f"RESULT (codec, SE1 length, [SE0 rise, SE0 fall, SE1] pulses) that differ from [1, 1, 2]: {bad}")
    assert not bad


@cocotb.test()
async def v83_pins_enable(top):
    """Pins enable = 0 with the chip running on random configuration: no pin driven. Then bit 9 drives them."""
    r = rng("v83"); h = Host(top, 15.0); st = stores(top); on = 0
    pads = lambda: str(top.uio_oe.value) + str(top.uio_out.value) + str(top.uo_out.value)[1:]     # x counts as driven
    for _ in range(25):
        await h.load(start=False, backdoor=True)
        for a, s in st.items():
            if a >= 0x800: s.value = r.getrandbits(len(s))
        await h.ctrl(GUARD)
        for bits in (GUARD | RUN, GUARD | HALT, GUARD | SRST | RUN):
            await h.ctrl(bits)
            for _ in range(25):
                h.pins = r.getrandbits(5); h.drive(); top.uio_in.value = r.getrandbits(8)
                await FallingEdge(top.clk); assert set(pads()) == {"0"}, (hex(bits), pads())
        await h.ctrl(GUARD | PINS)
        await h.clocks(4); on += "1" in pads()
    assert on > 15, "the pins never became active: the test proves nothing"


@cocotb.test()
async def v89_invert(top):
    """G-D1: output inverter of the bidirectional pins (0x906) in all four modes."""
    r = rng("v89"); d = top.dut
    for _ in range(24):
        mode, inv = [r.randrange(4) for _ in range(8)], r.getrandbits(8)
        h = await up(top, {**cells(**{f"uio{k}": m << 2 for k, m in enumerate(mode)}), 0x906: inv})
        for _ in range(8):
            x = r.getrandbits(19); d.xo.value = Force(x); await h.clocks(4); await FallingEdge(top.clk)
            for k in range(8):
                val, oe = (x >> 7 + k ^ inv >> k) & 1, x >> 15 + k % 4 & 1
                want = [(0, None), (1, val), (oe, val), (1 - val, 0)][mode[k]]
                got = u(top.uio_oe) >> k & 1, u(top.uio_out) >> k & 1
                assert got[0] == want[0] and (not want[0] or got[1] == want[1]), (k, mode[k], val, oe, got)
        d.xo.value = Release()
