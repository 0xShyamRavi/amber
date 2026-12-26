"""I2C controller end to end on the chip: host -> FIFOs -> rules -> operators -> open-drain pads -> target and back.
Program and settings are the architect's (amber2.protocols.i2c_controller). The bus, the target and every timing rule here are
written from NXP UM10204 rev 7 (3.1 and Table 11), not from the model."""
import os
import cocotb
from cocotb.triggers import FallingEdge, RisingEdge, Timer
from amber2.chip import AmberChip
from amber2.host.driver import config_words
from amber2.protocols import i2c_controller as i2c
from tfp_lib import u
from host import GUARD, HALT, PINS, RUN, SRST, Host, rng

START, SEND, ACK, NACK, STOP, DONE = 3, 1, 0, 5, 4, 4                    # entry tags of the program; doorbell interrupt
CLK = 1000 / 60                                                          # ns
# Table 11, ns: minimum times, VD = longest time from SCL low to valid data or ACK, and the highest clock rate in kHz
T11 = {"Sm": dict(HDSTA=4000, LOW=4700, HIGH=4000, SUSTA=4700, SUDAT=250, SUSTO=4000, BUF=4700, VD=3450, f=100),
       "Fm": dict(HDSTA=600, LOW=1300, HIGH=600, SUSTA=600, SUDAT=100, SUSTO=600, BUF=1300, VD=900, f=400),
       "Fm+": dict(HDSTA=260, LOW=500, HIGH=260, SUSTA=260, SUDAT=50, SUSTO=260, BUF=500, VD=450, f=1000)}
RISE = {"Sm": 60, "Fm": 18, "Fm+": 7}                                    # clocks: longest rise time of Table 11


class Bus:
    """Two wired-AND lines with a rise time, and one target. The target samples SDA at SCL rise and changes it `hd` clocks
    after SCL falls. reply(i): byte i of a read. nack_at: refuse written byte number n. stretch(b): clocks to hold SCL low
    after bit b of a byte (1 to 9)."""

    def __init__(self, h, addr=0x50, reply=lambda i: (i * 29 + 0x43) & 255, nack_at=None, stretch=lambda b: 0, rise=0, hd=5, q=1):
        self.wave = []; self.soft = None; self.q = q; rise, hd = rise * q, hd * q                          # q = 4: the bus lives in quarter clocks, stretch() counts them too
        self.h, self.addr, self.reply, self.nack_at, self.stretch, self.rise, self.hd = h, addr, reply, nack_at, stretch, rise, hd
        self.t, self.log, self.seen, self.bad, self.scl, self.sda = 0, [], [], [], 1, 1
        self.job = cocotb.start_soon(self.run())

    async def run(self):
        top = self.h.top; up = [99, 99]; low = 0; drive = []; hold = 0; mode = None; bits = []; nbyte = 0
        while True:
            if self.q == 1: await FallingEdge(top.clk)
            elif self.t % 4 == 0: await RisingEdge(top.clk); await Timer(1, "ns")      # right after the chip's outputs change
            else: await Timer(4167, "ps")                                 # the last one is 3 ns before the next clock edge
            self.t += 1
            oe, o = str(top.uio_oe.value), str(top.uio_out.value); pull = []
            for k, pin in enumerate((6, 7)):
                on = oe[7 - pin] == "1"
                if on and o[7 - pin] != "0": self.bad.append((self.t, f"uio[{pin}] drives high on an open-drain bus"))
                pull.append(on)
            while drive and drive[0][0] <= self.t: low = drive.pop(0)[1]
            pull[0] |= self.t < hold; pull[1] |= bool(low)
            for k in (0, 1): up[k] = 0 if pull[k] else up[k] + 1
            scl, sda = int(up[0] > self.rise), int(up[1] > self.rise)
            top.uio_in.value = scl << 6 | sda << 7
            if (scl, sda) != (self.scl, self.sda): self.log.append((self.t, scl, sda)); self.wave.append((self.t, (scl, sda)))
            if scl and self.scl and sda != self.sda:
                if not sda: self.seen.append("S"); mode, bits, nbyte = "addr", [], 0
                else:
                    self.seen.append("P")
                    if len(bits) > 1: self.bad.append((self.t, f"STOP after {len(bits)} bits of a byte"))
                    mode = None
                low, drive = 0, []
            elif scl and not self.scl: bits.append(sda)
            elif self.scl and not scl and mode:
                n = len(bits); hold = self.t + self.stretch(n) if n else 0; nxt = 0
                if n == 8:
                    v = int("".join(map(str, bits)), 2)
                    if mode == "addr": ok = v >> 1 == self.addr; nxt = ok
                    elif mode == "w": ok = nbyte != self.nack_at; nxt = ok
                elif n == 9:
                    v = int("".join(map(str, bits[:8])), 2); self.seen.append((v, bits[8])); bits = []
                    if mode == "addr": mode = "idle" if bits_nack(self.seen) else ("r" if v & 1 else "w"); nbyte = 0
                    else:
                        nbyte += 1
                        if mode == "r" and self.seen[-1][1]: mode = "idle"
                    if mode == "r": nxt = not self.reply(nbyte) >> 7
                elif mode == "r" and n: nxt = not self.reply(nbyte) >> (7 - n) & 1
                drive.append((self.t + self.hd, int(nxt)))
            self.scl, self.sda = scl, sda

    def timing(self, speed):
        """Every time of Table 11 on the logged edges. Returns the violations and the smallest value of each, in ns."""
        CLK = 1000 / 60 / self.q; lim, low, bad = T11[speed], {}, list(self.bad); scl = sda = 1; vd = None; vds = []; t = dict.fromkeys(("rise", "fall", "sda", "S", "P", "prev"))
        def need(name, a, now):
            if a is None: return
            ns = (now - a) * CLK; low[name] = min(low.get(name, 1e9), ns)
            if ns < lim[name] - .01: bad.append((now, f"t{name} {ns:.0f} ns"))
        for now, c, d in self.log:
            if d != sda and not c: vd = now - t["fall"] if t["fall"] else None
            if c and scl and d != sda:
                vd = None                                                    # SDA moved for a START or STOP: not data
                if not d: need("SUSTA", t["rise"] if t["rise"] and (t["P"] or 0) < t["rise"] else None, now); need("BUF", t["P"], now); t["S"], t["P"] = now, None
                else: need("SUSTO", t["rise"], now); t["P"] = now; t["prev"] = None
            if c and not scl:
                need("LOW", t["fall"], now); need("SUDAT", t["sda"], now); t["rise"] = now
                if t["prev"] and 1e6 / ((now - t["prev"]) * CLK) > lim["f"] + .01: bad.append((now, f"SCL period {(now - t['prev']) * CLK:.0f} ns"))
                if t["prev"]: low["period"] = min(low.get("period", 1e9), (now - t["prev"]) * CLK)
                t["prev"] = now
            if scl and not c:
                if vd is not None:
                    vds.append((now, vd * CLK, (t["rise"] - t["fall"]) * CLK if t["rise"] and t["fall"] else 0))
                vd = None
                if t["S"]: need("HDSTA", t["S"], now); t["S"] = None
                else: need("HIGH", t["rise"], now)
                t["fall0"], t["fall"] = t["fall"], now
            if d != sda: t["sda"] = now
            scl, sda = c, d
        # Table 11 note 3: the maximum holds only while the LOW period is not stretched (by anyone); else tSU;DAT counts
        for now, v, lo in vds:
            if lo <= low["LOW"] + 3 * CLK:
                low["VD"] = max(low.get("VD", 0), v)
                if v > lim["VD"] + .01: bad.append((now, f"tVD {v:.0f} ns"))
        return bad, low


def bits_nack(seen): return seen[-1][1]


async def begin(top, speed="Fm", backdoor=True, **kw):
    s = AmberChip(); i2c.setup(s, speed); w = config_words(s, i2c.image()); w[0x8F4] = 0
    top.uio_in.value = 0xC0
    h = Host(top, 15.0); b = Bus(h, **kw)
    await h.load(open(i2c.PROGRAM).read(), {a: v for a, v in w.items() if a >= 0x580}, start=False, backdoor=backdoor, profile="spec")
    h.speed(10.0); await h.hold(); h.speed(15.0); await h.start(); await h.clocks(100)
    b.log, b.seen, b.bad = [], [], []
    return h, b


rev = lambda x: int(f"{x:08b}"[::-1], 2)                                 # host rule: S3 sends LSB first


async def send(h, parts):
    """parts: ("w", addr, bytes) or ("r", addr, count), joined by repeated STARTs."""
    for kind, a, x in parts:
        await h.push(0, START, [rev(a << 1 | (kind == "r"))])
        for tag, d in ([(SEND, rev(v)) for v in x] if kind == "w" else [(ACK, 0xFF)] * (x - 1) + [(NACK, 0xFF)]): await h.push(0, tag, [d])
    await h.push(0, STOP, [0])


async def finish(h):
    for _ in range(400):
        await h.clocks(500); h.speed(10.0); s = await h.status(); h.speed(15.0)
        if s["pending"] & DONE: await h.irqctl(0, DONE); assert not s["overflow"]; return
    raise AssertionError("no doorbell")


async def received(h, n):
    h.speed(10.0); r = [(t, d) for v, t, d in await h.pop(0, n + 1) if v]; h.speed(15.0); return r


def expect(b, parts):
    """What must be on the bus: S, (byte, ninth bit) ..., P. A NACK ends the transfer early."""
    out = []
    for kind, a, x in parts:
        ok = a == b.addr; out += ["S", (a << 1 | (kind == "r"), int(not ok))]
        if not ok: break
        if kind == "r": out += [(b.reply(i), int(i == x - 1)) for i in range(x)]
        else:
            for i, v in enumerate(x):
                out.append((v, int(i == b.nack_at)))
                if i == b.nack_at: return out + ["P"]
    return out + ["P"]


async def check(top, h, b, parts, speed):
    want = expect(b, parts); await send(h, parts); await finish(h); await h.clocks(50)
    assert b.seen == want, f"{speed} {parts}: bus {b.seen}, expected {want}"
    assert (b.scl, b.sda) == (1, 1), "bus not free after STOP"
    bad, low = b.timing(speed)
    if b.soft is not None: b.soft += [x[1] for x in bad]                 # collect them all; the caller judges
    else: assert not bad, (speed, bad[:4])
    e, first = [], 0                                                     # host: every byte on the bus; tag 3 first, tag 0 NACK
    for x in want:
        if x == "S": first = 8
        elif x != "P": e.append((first | x[1], x[0])); first = 0
    got = await received(h, len(e)); assert got == e, f"host received {got}, expected {e}"
    assert not await h.read(0x922) >> 36 & 0xFFF
    b.log, b.seen = [], []; return low


async def series(top, speed, transfers, soft=None, **kw):
    h, b = await begin(top, speed, **kw); m = {}; b.soft = soft
    for p in transfers:
        for k, v in (await check(top, h, b, p, speed)).items(): m[k] = max(m.get(k, 0), v) if k == "VD" else min(m.get(k, 1e9), v)
    b.job.cancel(); return m


BASIC = [[("w", 0x50, [0x00, 0xFF, 0xA5])], [("r", 0x50, 3)], [("w", 0x50, [0x12]), ("r", 0x50, 2)]]


async def speed_test(top, speed):
    for rise in (0, RISE[speed]):
        m = await series(top, speed, BASIC, rise=rise)
        top._log.info(f"RESULT {speed}, rise time {rise} clocks, smallest times in ns: " + ", ".join(f"{k} {v:.0f}" for k, v in sorted(m.items())))


@cocotb.test()
async def i2c_standard(top): await speed_test(top, "Sm")


@cocotb.test()
async def i2c_fast(top): await speed_test(top, "Fm")


@cocotb.test()
async def i2c_fast_plus(top): await speed_test(top, "Fm+")


@cocotb.test()
async def i2c_random(top):
    """Random writes, reads and repeated STARTs, target with random hold time."""
    r = rng("i2c")
    for speed in ("Fm", "Fm+"):
        tr = [[("w", 0x2B, [r.randrange(256) for _ in range(r.randrange(1, 5))]) if r.random() < .5 else ("r", 0x2B, r.randrange(1, 5)) for _ in range(r.randrange(1, 4))] for _ in range(6)]
        await series(top, speed, tr, addr=0x2B, rise=r.randrange(8), hd=r.randrange(1, 20))


@cocotb.test()
async def i2c_nack(top):
    """Nobody answers the address; a written byte is refused. The rest of the transfer is dropped, STOP follows, the next one works."""
    await series(top, "Fm", [[("w", 0x33, [1, 2])], BASIC[0], [("r", 0x33, 3)], [("w", 0x33, [1]), ("r", 0x50, 2)], BASIC[1]])
    for n in (0, 1, 2): await series(top, "Fm+", [BASIC[0], BASIC[1]], nack_at=n)


async def stretch_sweep(top, speed, transfers):
    """The target holds SCL low in every bit, one clock longer each time, so that the release meets the step timer in every
    phase; then random lengths, and long holds after bit 8 or 9. Every time of Table 11 is exact, every SCL period too."""
    step = i2c.SPEED[speed][0]; low = i2c.SPEED[speed][1] * step; r = rng(f"stretch{speed}")
    for rise in (0, RISE[speed]):
        n = [0]
        def sweep(b): n[0] += 1; return low + n[0] % (step + 1)
        m = await series(top, speed, transfers, stretch=sweep, rise=rise); assert n[0] > step, (n, step)
        for f in (lambda b: r.randrange(2 * low), lambda b: 900 * (b == 8), lambda b: 900 * (b == 9)):
            for k, v in (await series(top, speed, BASIC[2:] if speed != "Sm" else BASIC[1:2], stretch=f, rise=rise)).items(): m[k] = max(m.get(k, 0), v) if k == "VD" else min(m.get(k, 1e9), v)
        top._log.info(f"RESULT {speed} stretched, rise time {rise} clocks, {n[0]} bits in {step + 1} phases, smallest times in ns: " + ", ".join(f"{k} {v:.0f}" for k, v in sorted(m.items())))


async def any_moment(top, speed):
    """The target lets SCL go at any moment, not only with our clock: quarters of a clock against every phase of the step, then
    random lengths. All violations are collected first, so that the message shows the worst one."""
    if os.environ.get("I2C_SPEED"): i2c.SPEED[speed] = tuple(map(int, os.environ["I2C_SPEED"].split(",")))      # to try settings
    step, lo, _ = i2c.SPEED[speed]; low = lo * step; n = [0]; bad = []; m = {}; r = rng(f"moment{speed}")
    def sweep(b): n[0] += 1; return 4 * low + n[0] * 5 % (4 * step + 4)
    for f in (sweep, lambda b: r.randrange(8 * low), lambda b: 4 * low + r.randrange(-24, 24)):
        for rise in (0, RISE[speed]):
            for k, v in (await series(top, speed, BASIC, soft=bad, stretch=f, rise=rise, q=4)).items(): m[k] = max(m.get(k, 0), v) if k == "VD" else min(m.get(k, 1e9), v)
    top._log.info(f"RESULT {speed} {i2c.SPEED[speed]}, {n[0]} bits in the sweep, smallest times in ns: " + ", ".join(f"{k} {v:.1f}" for k, v in sorted(m.items())))
    kinds = {}
    for x in bad: k = x.rsplit(" ", 2); kinds.setdefault(k[0], []).append(int(k[1]))
    assert not bad, (speed, {k: f"{len(v)} times, {min(v)} to {max(v)} ns" for k, v in kinds.items()})


@cocotb.test()
async def i2c_any_moment_fast(top): await any_moment(top, "Fm")


@cocotb.test()
async def i2c_any_moment_fast_plus(top): await any_moment(top, "Fm+")


@cocotb.test()
async def i2c_any_moment_standard(top): await any_moment(top, "Sm")


@cocotb.test()
async def i2c_stretch_fast(top): await stretch_sweep(top, "Fm", BASIC)


@cocotb.test()
async def i2c_stretch_fast_plus(top): await stretch_sweep(top, "Fm+", BASIC)


@cocotb.test()
async def i2c_stretch_standard(top): await stretch_sweep(top, "Sm", BASIC + [[("w", 0x50, [0x5A, 0x3C, 0x81, 0x7E, 0x00])]])


@cocotb.test()
async def i2c_over_the_host_link(top): await series(top, "Fm+", BASIC, backdoor=False)


@cocotb.test()
async def i2c_queued(top):
    """Three transfers queued at once: bus free time between them."""
    h, b = await begin(top, "Fm+"); want = []
    for p in BASIC: await send(h, p); want += expect(b, p)
    for _ in range(60):
        await h.clocks(1000)
        if b.seen.count("P") == 3: break
    await h.clocks(200); assert b.seen == want, b.seen; bad, low = b.timing("Fm+"); assert not bad, bad[:4]; assert "BUF" in low


@cocotb.test()
async def i2c_abort_and_restart(top):
    """Halt and soft reset at many points: the pads let go, and after the bus is free the next transfer is right."""
    for k in range(10):
        h, b = await begin(top, "Fm+"); await send(h, BASIC[0]); await h.clocks(100 + 211 * k)
        await h.ctrl(GUARD | HALT); await h.clocks(40); await h.ctrl(GUARD | HALT | SRST); await h.clocks(60); await h.irqctl(0, 0xFF)
        assert (str(top.uio_oe.value)[0], str(top.uio_oe.value)[1]) == ("0", "0"), f"point {k}: a pad still pulls"
        b.job.cancel(); b = Bus(h); await h.ctrl(GUARD | PINS | RUN); await h.clocks(60); b.log, b.seen, b.bad = [], [], []
        await check(top, h, b, BASIC[2], "Fm+"); b.job.cancel()
