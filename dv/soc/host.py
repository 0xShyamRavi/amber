"""Host side of the SPI link, written from the host interface datasheet (sections 2, 3, 6, 8)."""
import os, random
from cocotb.triggers import ClockCycles, Timer
from tfp_lib import model_image, u

CTRL, RB = 0x910, 0x920
RUN, SRST, HALT, CLR, GUARD, PINS = 1, 2, 4, 8, 0x100, 0x200


def rng(name=""):
    return random.Random(f"{os.environ.get('SEED', 1)}.{name}")


class Host:
    def __init__(self, top, mhz=10.0, r=None, jitter=0.0):
        self.top, self.d, self.r = top, top.dut, r or rng("host")
        self.sck, self.cs, self.mosi, self.pins = 0, 1, 0, 0
        self.jitter = jitter
        self.speed(mhz)
        self.drive()

    def speed(self, mhz):
        self.half = 500_000 / mhz              # ps

    def drive(self):
        self.top.ui_in.value = self.pins << 3 | self.mosi << 2 | self.cs << 1 | self.sck

    async def wait(self, k=1.0):
        t = self.half * k
        if self.jitter: t += self.half * self.jitter * self.r.uniform(0, 1)      # only ever slower
        await Timer(max(1, round(t)), "ps")

    async def inputs(self, v):
        self.pins = v; self.drive(); await self.clocks(8)

    async def clocks(self, n):
        await ClockCycles(self.top.clk, n)

    async def reset(self):
        self.top.rst_n.value = 0
        await self.clocks(4)
        self.top.rst_n.value = 1
        await self.clocks(6)

    async def begin(self):
        await Timer(self.r.randrange(1, 16667), "ps")      # any phase against clk
        self.cs = 0; self.drive(); await self.wait(2)

    async def bits(self, byte, n=8):
        rx = 0
        for i in range(7, 7 - n, -1):
            self.mosi, self.sck = byte >> i & 1, 0
            self.drive(); await self.wait()
            m = str(self.top.uo_out.value)[0]               # sampled just before SCK rises
            rx = rx << 1 | (m == "1")
            self.sck = 1; self.drive(); await self.wait()
        self.sck = 0; self.drive()
        return rx

    async def end(self):
        await self.wait(1); self.cs = 1; self.drive(); await self.wait(4)
        await self.clocks(4)

    async def frame(self, tx, extra_bits=0):
        await self.begin()
        rx = [await self.bits(b) for b in tx]
        if extra_bits: await self.bits(0xA5, extra_bits)
        await self.end()
        return rx

    async def write(self, addr, words, L=8):
        words = [words] if isinstance(words, int) else words
        await self.frame([0x10 | addr >> 8, addr & 255, L - 1] + [b for w in words for b in (w & (1 << 8 * L) - 1).to_bytes(L, "little")])

    async def read(self, addr, n=1, L=8):
        rx = (await self.frame([0x20 | addr >> 8, addr & 255, L - 1, 0] + [0] * (n * L)))[4:]
        w = [int.from_bytes(bytes(rx[i * L:(i + 1) * L]), "little") for i in range(n)]
        return w[0] if n == 1 else w

    async def push(self, port, tag, data):
        await self.frame([0x30 | port, tag, *data])

    async def pop(self, port, n):
        rx = (await self.frame([0x40 | port, 0] + [0] * (2 * n)))[2:]
        return [(rx[2 * i] >> 7, rx[2 * i] & 15, rx[2 * i + 1]) for i in range(n)]

    async def status(self):
        return dict(zip(("pending", "mask", "nonempty", "full", "overflow"), (await self.frame([0x50] + [0] * 6))[2:]))

    async def irqctl(self, mask, clear=None):
        await self.frame([0x60, mask] + ([] if clear is None else [clear]))

    async def ctrl(self, v):
        await self.write(CTRL, v, 2)

    async def hold(self):
        """Step 1 of the load sequence: global halt, guard on, pins off. Every write is allowed after it."""
        await self.ctrl(GUARD | HALT); await self.quiesce()

    async def start(self):
        """Steps 4 to 8 of the load sequence (host datasheet v0.4)."""
        await self.ctrl(GUARD | HALT | SRST); await self.clocks(16)
        await self.irqctl(0, 0xFF)
        await self.ctrl(GUARD | PINS | RUN)
        await self.irqctl(0, 0x10)

    async def quiesce(self):
        for _ in range(20):
            if await self.read(RB) >> 17 & 1: return
        raise AssertionError("never quiesced")

    async def load(self, src=None, cfg=None, start=True, backdoor=False, profile="g1"):
        """Load sequence of section 8: every configuration word once, then run. backdoor=True puts the
        words straight into the latches and the SRAM: same result, for tests that are not about SPI."""
        gates = "GATES" in os.environ.get("DV_FEATURES", "")
        if gates: backdoor = False; self.top.cmp.value = 0; old = self.half; self.speed(15.0)      # the netlist has no back door
        if not backdoor:
            await self.reset(); await self.hold()
        mem, w = [0] * 256, {}
        for base, n in ((0x200, 64), (0x300, 8), (0x380, 4), (0x480, 16), (0x580, 16), (0x800, 58), (0x880, 64),
                        (0x8C0, 1), (0x8C8, 7), (0x8D0, 2), (0x900, 8), (0x908, 2), (0xA00, 352), (0x8F4, int(hasattr(self.d, "u_ten")))):
            w.update({base + i: 0 for i in range(n)})
        ev = 0
        if src:
            img = model_image(src, profile) if isinstance(src, str) else src                 # or a random program of progen
            mem, ev = img.mem, img.evmode
            if isinstance(mem, dict): mem = [mem.get(i, 0) for i in range(256)]
            for s in range(4):
                w.update({0x200 + 16 * s + j: v for j, v in enumerate(img.psel[s])})
                w[0x300 + 2 * s], w[0x380 + s] = img.cu[s], img.prio[s]
            w.update({0x480 + i: v for i, v in enumerate(img.gtm)})
        w.update(cfg or {})
        if backdoor:
            self.top.rst_n.value = 0; await self.clocks(3)      # operators start from a clean state
            st = stores(self.top)
            for a, h in st.items(): h.value = (ev if a == 0x500 else w.get(a, 0)) & (1 << len(h)) - 1
            arr = self.d.u_t.g_fl.u_eng.u_mem.g_r48.u_rule.i_SRAM_1P_behavioral_bm_bist.memory
            for i, v in enumerate(mem[:213]): arr[i].value = v
            await self.clocks(2); self.top.rst_n.value = 1; await self.clocks(6)
            if start: await self.ctrl(GUARD | PINS | RUN)
            return
        if src:
            last = max([i for i, v in enumerate(mem[:170]) if v] + [0])
            await self.write(0, mem[:last + 1], 6)
        await self.write(170, mem[170:213], 6)
        await self.write(0x500, ev, 8)
        a = sorted(w); i = 0
        while i < len(a):                                    # consecutive addresses share a frame
            j = i
            while j + 1 < len(a) and a[j + 1] == a[j] + 1: j += 1
            await self.write(a[i], [w[x] for x in a[i:j + 1]], 3 if a[i] < 0x400 else 2)
            i = j + 1
        st = await self.read(RB)
        assert not st >> 18 & 1, "guard error during the load"
        if start:                                            # steps 4 to 8 of host datasheet v0.4
            await self.start()
        if gates: self.top.cmp.value = 1; self.half = old


def stores(top):
    """{config address: handle of the latch word} for every tia_store in the chip, by datasheet address."""
    d, m = top.dut, {}
    cw = lambda c, base: m.update({base + i: g.u_w.m for i, g in enumerate(c.g_w)})
    for n in range(58): m[0x800 + n] = d.u_xb.g_out[n].g_ctx[0].u_sel.m
    for e in range(64): m[0x880 + e] = d.u_fsm.g_e[e].u_e.m
    cw(d.u_fsm.g_geo.u_cfg, 0x8C0); cw(d.u_lmi.u_cfg, 0x8C8); cw(d.u_lmo.u_cfg, 0x8D0)
    cw(d.u_pins.u_gpio.u_cfg, 0x900); m[0x907] = d.u_psc.u_c.m
    try: m[0x906] = d.u_pins.u_gpio.u_inv.m
    except AttributeError: pass                          # G1 has no output inverter (G-D1)
    try: m[0x8F4] = d.u_ten.m
    except AttributeError: pass                          # before R-TXN
    for i in range(2): cw(d.u_pins.u_pc.g_c[i].u.u_cfg, 0x908 + i)
    for k in range(6): cw(d.g_t[k].u.u_cfg, 0xA00 + 16 * k)
    cw(d.u_presc.u_cfg, 0xA60)
    for k in range(4): cw(d.g_s[k].u.u_cfg, 0xA70 + 16 * k); cw(d.g_s[k].u_r.u_cfg, 0xAB0 + 16 * k)
    for c in range(6): cw(d.u_glue.g_c[c].u_cfg, 0xAF0 + 2 * c)
    for k in range(3): cw(d.g_l[k].u.u_cfg, 0xB00 + 16 * k); cw(d.g_l[k].u_p.u_cfg, 0xB30 + 16 * k)
    for p in range(16): m[0x580 + p] = d.u_fab.g_sel[p].u_c.m
    e = d.u_t.g_fl.u_eng
    for s in range(4):
        for j in range(16 if s < 2 else 8): m[0x200 + 16 * s + j] = e.g_slot[s].g_ps[j].g_on.u_ps.m
        m[0x380 + s] = e.g_slot[s].u_pr.m; m[0x300 + 2 * s] = e.g_slot[s].g_cu[0].g_on.u_cfg.m
    for i in range(16): m[0x480 + i] = e.g_gtm[64 + i].g_u.u_tm.m
    m[0x500] = d.u_t.g_ev.u_ev.g_mode.u_lm.m
    return m
