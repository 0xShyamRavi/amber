"""SPI controller end to end on the chip: host -> FIFOs -> rules -> operators -> pads -> SPI target and back.
Program and settings are the architect's (amber2.protocols.spi_controller); the target and all timing rules here are written
from the Motorola SPI Block Guide V04.01, 4.4, not from the model."""
import cocotb
from cocotb.triggers import FallingEdge
from amber2.chip import AmberChip
from amber2.host.driver import config_words
from amber2.protocols import spi_controller as spi
from tfp_lib import u
from host import GUARD, HALT, PINS, RUN, SRST, Host, rng

TXP, RXP, T_LEN, T_DATA, DONE = 2, 2, 2, 0, 4


class Target:
    """Samples the pads once per clock. miso: answers bit by bit; log: every change of (SS, SCK, MOSI) with its clock."""

    def __init__(self, h, mode, reply, lsb=False, tco=0):
        self.h, self.cpol, self.cpha, self.reply, self.lsb, self.tco = h, mode >> 1, mode & 1, reply, lsb, tco
        self.wave = []; self.log, self.t, self.x, self.job = [], 0, 0, cocotb.start_soon(self.run())

    def bit(self, k): return self.reply(k // 8) >> (k % 8 if self.lsb else 7 - k % 8) & 1

    async def run(self):
        top, last, n, out = self.h.top, None, 0, []
        while True:
            await FallingEdge(top.clk); self.t += 1
            oe, o, uo = str(top.uio_oe.value), str(top.uio_out.value), str(top.uo_out.value)
            pad = [int(o[7 - i] == "1") if oe[7 - i] == "1" else {5: 1, 4: self.cpol}.get(i, 0) for i in range(8)]     # pulls: idle level
            top.uio_in.value = sum(b << i for i, b in enumerate(pad))
            ss, sck, mosi = pad[5], pad[4], int(uo[7] == "1")
            if last and ss != last[0]:
                n = 0; out = [(self.t + self.tco, self.bit(0))] if not ss and not self.cpha else []
            if last and not ss and not last[0] and sck != last[1]:
                n += 1
                if n % 2 == (1 if self.cpha else 0): out.append((self.t + self.tco, self.bit(n // 2)))   # change edge
            if last != (ss, sck, mosi): self.log.append((self.t, ss, sck, mosi)); last = (ss, sck, mosi)
            while out and out[0][0] <= self.t:
                v = out.pop(0)[1]
                if self.h.pins & 1 != v: self.h.pins = self.h.pins & ~1 | v; self.h.drive()
            w = (sck, ss, mosi, self.h.pins & 1)
            if not self.wave or self.wave[-1][1] != w: self.wave.append((self.t, w))

    def analyse(self, period):
        """Transfers as lists of bytes, with every rule of the guide checked on the logged edges."""
        half, frames, bad, gaps, setup, hold = period / 2, [], [], [], 999, 999
        ss = 1; t_up = t_edge = t_mosi = t_smp = None; sck = self.cpol; mosi = None; bits = []; n = 0; t_down = 0
        for t, s, c, m in self.log:
            if mosi is not None and m != mosi:
                if not s and t_smp is not None: hold = min(hold, t - t_smp)
                t_mosi = t
            if ss and not s:
                if c != self.cpol: bad.append((t, "SCK not at its idle level at SS fall"))
                if t_up is not None and t - t_up < half: bad.append((t, f"idle time tI {t - t_up}"))
                t_down, t_edge, t_smp, bits, n = t, None, None, [], 0
            elif not s and c != sck:
                if n == 0 and t - t_down < half: bad.append((t, f"lead time tL {t - t_down}"))
                if n and t - t_edge < period // 2: bad.append((t, f"half period {t - t_edge}"))
                if n: gaps.append(t - t_edge)
                n += 1; t_edge = t
                if n % 2 == (0 if self.cpha else 1):
                    bits.append(m); t_smp = t; setup = min(setup, t - t_mosi if t_mosi is not None else 999)
                    if t_mosi == t: bad.append((t, "MOSI changes with the sampling edge"))
            elif not ss and s:
                if n % 16: bad.append((t, f"SS rises after {n} edges"))
                if t_edge is not None and t - t_edge < half: bad.append((t, f"trail time tT {t - t_edge}"))
                by = [bits[i:i + 8] for i in range(0, len(bits), 8)]
                frames.append([sum(b << (i if self.lsb else 7 - i) for i, b in enumerate(x)) for x in by]); t_up = t; t_smp = None
            elif s and ss and c != sck and t_up is not None: bad.append((t, "SCK moves while SS is high"))
            ss, sck, mosi = s, c, m
        return frames, bad, gaps, setup, hold, ss


REPLY = lambda i: (i * 37 + 0x5B) & 255


async def begin(top, mode, period, lsb=False, tco=0, backdoor=True, reply=REPLY):
    s = AmberChip(); spi.setup(s, mode, period, lsb); w = config_words(s, spi.image(period)); w[0x8F4] = 0
    src = open(spi.PROGRAM).read().replace("@GAP@", str((period + 1) // 2))
    top.uio_in.value = 0x20 | (mode >> 1) << 4
    h = Host(top, 15.0); tg = Target(h, mode, reply, lsb, tco)
    await h.load(src, {a: v for a, v in w.items() if a >= 0x580}, start=False, backdoor=backdoor, profile="spec")
    h.speed(10.0); await h.hold(); h.speed(15.0); await h.start(); await h.clocks(20); tg.log = tg.log[-1:]
    return h, tg


async def send(h, data):
    await h.push(TXP, T_LEN, [len(data) & 255]); await h.push(TXP, T_DATA, data)


async def receive(h, n):
    h.speed(10.0); r = [d for v, _, d in await h.pop(RXP, n + 1) if v]; h.speed(15.0); return r


async def done(h, period, n):
    """Waits for the doorbell interrupt; it must come."""
    for _ in range(40):
        await h.clocks((n * 8 + 8) * period // 8 + 40); h.speed(10.0); s = await h.status(); h.speed(15.0)
        if s["pending"] & DONE: await h.irqctl(0, DONE); return s
    raise AssertionError("no doorbell")


def modes(periods):
    return [(m, p) for m in range(4) for p in periods]


async def duplex(top, cases, n=6, **kw):
    r = rng("spi"); low = [999, 999]
    for m, p in cases:
        h, t = await begin(top, m, p, **kw); data = [0x80, 0x01, 0xFF, 0x00] + [r.randrange(256) for _ in range(n - 4)]
        await send(h, data); s = await done(h, p, n); await h.clocks(2 * p)
        fr, bad, gaps, su, ho, ss = t.analyse(p); got = await receive(h, n); st = await h.read(0x922)
        assert not bad and fr == [data] and ss == 1, f"mode {m} period {p}: sent {fr}, expected {data}, rules {bad[:3]}"
        assert got == [REPLY(i) for i in range(n)], f"mode {m} period {p}: received {got}"
        assert set(gaps) == {p // 2, p - p // 2}, f"mode {m} period {p}: half periods {sorted(set(gaps))}"
        assert not st >> 36 & 0xFFF and not s["overflow"]
        low = [min(low[0], su - p // 2), min(low[1], ho - p // 2)]; t.job.cancel()
    top._log.info(f"RESULT {len(cases)} cases; smallest MOSI setup, hold compared with half a period: {low} clocks")


@cocotb.test()
async def spi_modes_fast(top):
    """Four modes at 15 and 12 MHz: bytes both ways, no pause between bytes, all rules of the guide."""
    await duplex(top, modes((4, 5)))


@cocotb.test()
async def spi_20_mhz(top):
    """20 MHz is faster than the host link (15 MHz): bytes that already wait in the FIFO go out without a pause; a transfer that
    starts while the host still sends pauses SCK between bytes, and stays right."""
    for m in range(4):
        h, t = await begin(top, m, 3); first, data = [0x55] * 20, [0x80, 0x01, 0xA5, 0xFF, 0x00, 0x3C]
        await h.push(TXP, T_LEN, [20]); await h.push(TXP, T_DATA, first[:10]); await h.clocks(200)      # the first one waits for its last bytes
        await h.push(TXP, T_DATA, first[10:])
        await h.clocks(500); fr, bad, _, _, _, ss = t.analyse(3); assert not bad and fr == [first] and ss == 1, (m, fr, bad[:3])
        assert await receive(h, 20) == [REPLY(i) for i in range(20)]
        t.job.cancel()
        h, t = await begin(top, m, 3)
        await h.ctrl(GUARD | PINS | HALT | RUN); await send(h, data); t.log = t.log[-1:]                 # queued while the rules are halted
        await h.ctrl(GUARD | PINS | RUN); await h.clocks(300); fr, bad, gaps, _, _, ss = t.analyse(3)
        assert not bad and fr == [data] and ss == 1 and set(gaps) == {1, 2}, (m, fr, bad[:3], sorted(set(gaps)))
        assert await receive(h, 6) == [REPLY(i) for i in range(6)]; t.job.cancel()


@cocotb.test()
async def spi_modes_slow(top): await duplex(top, modes((8, 17, 60)))


@cocotb.test()
async def spi_lsb_first(top): await duplex(top, [(0, 6), (3, 6)], lsb=True)


@cocotb.test()
async def spi_late_target(top):
    """The target answers up to half a period late."""
    for p, tco in ((4, 2), (5, 2), (6, 3), (12, 6)): await duplex(top, modes((p,)), n=5, tco=tco)


@cocotb.test()
async def spi_over_the_host_link(top):
    """The whole configuration goes over SPI, as a host does it."""
    await duplex(top, [(0, 4), (3, 8)], backdoor=False)


@cocotb.test()
async def spi_queued_transfers(top):
    """Transfers wait in the FIFO: SS high, lead and trail times hold between them; tag bit 3 marks the first byte."""
    for m, p in ((0, 4), (1, 20), (2, 9), (3, 60), (0, 200)):
        h, t = await begin(top, m, p); want = [[1], [2, 3], [0xA5], [7, 8, 9]]
        for d in want: await send(h, d)
        await h.clocks(p * (7 * 8 + 4 * 6) + 500); fr, bad, _, _, _, ss = t.analyse(p)
        assert not bad and fr == want and ss == 1, (m, p, fr, bad[:3])
        h.speed(10.0); e = [x for x in await h.pop(RXP, 8) if x[0]]; h.speed(15.0)
        assert [x[1] >> 3 for x in e] == [1, 1, 0, 1, 1, 0, 0] and [x[2] for x in e] == [REPLY(i) for d in want for i in range(len(d))]; t.job.cancel()


@cocotb.test()
async def spi_late_data(top):
    """The length first, the bytes one by one: SCK pauses at its idle level, SS stays low."""
    for m in range(4):
        h, t = await begin(top, m, 8); await h.push(TXP, T_LEN, [4]); await h.clocks(300)
        assert t.log[-1][1:3] == (0, m >> 1), t.log[-3:]
        for b in (0x11, 0x22, 0x33, 0x44): await h.push(TXP, T_DATA, [b]); await h.clocks(300)
        fr, bad, _, _, _, ss = t.analyse(8); assert not bad and fr == [[0x11, 0x22, 0x33, 0x44]] and ss == 1, (m, fr, bad[:3])
        assert await receive(h, 4) == [REPLY(i) for i in range(4)]; t.job.cancel()


@cocotb.test()
async def spi_256_bytes(top):
    """One transfer of 256 bytes through 64-entry FIFOs, the host refills while it runs."""
    r = rng("long"); h, t = await begin(top, 0, 24); data = [r.randrange(256) for _ in range(256)]; got = []
    await h.push(TXP, T_LEN, [0])
    for i in range(0, 256, 32):
        await h.push(TXP, T_DATA, data[i:i + 32]); await h.clocks(32 * 8 * 24 + 60); got += await receive(h, 32)
    await h.clocks(400); got += await receive(h, 2); fr, bad, _, _, _, ss = t.analyse(24)
    assert not bad and fr == [data] and got == [REPLY(i) for i in range(256)] and ss == 1, (len(fr), len(got), bad[:3])
    assert not await h.read(0x922) >> 36 & 0xFFF


@cocotb.test()
async def spi_abort_and_restart(top):
    """Halt and soft reset in the middle of a transfer at many points; the next transfer is complete and in step."""
    for k in range(12):
        m, p = k % 4, 16; h, t = await begin(top, m, p); await send(h, [0xFF, 0x00, 0xFF, 0x3C]); await h.clocks(30 + 19 * k)
        await h.ctrl(GUARD | HALT); await h.clocks(40); await h.ctrl(GUARD | HALT | SRST); await h.clocks(40); await h.irqctl(0, 0xFF)
        await h.ctrl(GUARD | PINS | RUN); await h.clocks(20); t.log = t.log[-1:]
        await send(h, [0x96, 0x0F]); await done(h, p, 2); await h.clocks(2 * p); fr, bad, _, _, _, ss = t.analyse(p)
        assert not bad and fr == [[0x96, 0x0F]] and ss == 1, (k, fr, bad[:3])
        assert await receive(h, 2) == [REPLY(0), REPLY(1)], k; t.job.cancel()


@cocotb.test()
async def spi_wrong_mode_shows(top):
    """The target is not tuned to the chip: with any other mode the check must fail."""
    for m in range(4):
        for wrong in range(4):
            h, t = await begin(top, m, 8); t.cpol, t.cpha = wrong >> 1, wrong & 1; await send(h, [0x81, 0x3C]); await h.clocks(8 * 24 + 100)
            fr, bad, *_ = t.analyse(8); good = not bad and fr == [[0x81, 0x3C]] and await receive(h, 2) == [REPLY(0), REPLY(1)]
            assert good == (m == wrong), (m, wrong); t.job.cancel()
