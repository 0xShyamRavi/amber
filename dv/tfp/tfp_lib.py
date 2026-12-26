"""Common code of the TIA + fabric + pool benches: clocking, config load, observation."""
import cocotb
from cocotb.triggers import FallingEdge, ReadOnly, RisingEdge, Timer
from amber2.system import TiaSystem

HALF = 8333
INPUTS = ("start ovf_clr halt_req cfg_we cfg_addr cfg_wdata op_ev gp_src caps x_push x_din x_pop "
          "x_wc x_wd x_rr x_rw rf_init rf_val txn_off").split()
PULSES = "start ovf_clr op_ev gp_src x_push x_pop x_wc x_wd x_rr x_rw".split()


def u(h):
    v = h.value
    return v.to_unsigned() if hasattr(v, "to_unsigned") else int(v)


class Bench:
    """One `clock()` = one clock period. Inputs set before the call are seen by that period's rising
    edge at its end; combinational outputs are sampled in the middle of the period."""

    def __init__(self, dut):
        self.dut, self.t, self._d = dut, 0, {}

    async def reset(self):
        d = self.dut
        d.clk.value = 0
        for n in INPUTS:
            getattr(d, n).value = 0
        d.rst_n.value = 0
        for _ in range(3):
            await self.clock()
        d.rst_n.value = 1
        await self.clock()

    def set(self, **kw):
        for k, v in kw.items():
            if self._d.get(k, 0) != v:
                getattr(self.dut, k).value = v
                self._d[k] = v

    async def half(self):
        """Low half of the period, inputs applied: combinational values are valid after this."""
        self.dut.clk.value = 0
        await Timer(HALF, "ps")

    async def edge(self):
        self.dut.clk.value = 1
        await Timer(HALF, "ps")
        self.t += 1

    async def clock(self):
        await self.half()
        await self.edge()

    async def cfg(self, addr, data):
        self.set(cfg_we=1, cfg_addr=addr, cfg_wdata=data)
        await self.clock()
        self.set(cfg_we=0)
        await self.clock()          # hold rule: address and data stay for one more clock

    async def load_image(self, img, gsel=None):
        await self.load_raw(img.mem, img.psel, img.cu, img.prio, img.gtm, img.evmode, gsel or [0] * 16)

    async def load_raw(self, mem, psel, cu, prio, gtm, evmode, gsel):
        cu, prio, gtm = (list(x) + [0] * 16 for x in (cu, prio, gtm))    # unused words are written as 0
        for a, w in (mem.items() if isinstance(mem, dict) else enumerate(mem)):
            await self.cfg(a, w)
        for s in range(4):
            for j in range(16 if s < 2 else 8):
                await self.cfg(0x200 + 16 * s + j, psel[s][j] if j < len(psel[s]) else 0)
            await self.cfg(0x300 + 2 * s, cu[s])
            await self.cfg(0x380 + s, prio[s])
        for i in range(16):
            await self.cfg(0x480 + i, gtm[i])
            await self.cfg(0x580 + i, gsel[i])
        await self.cfg(0x500, evmode)

    async def flush(self):
        """Second reset after the config load. Config survives it; events that the unprogrammed
        event-select latches let through (X in simulation) are cleared."""
        self.dut.rst_n.value = 0
        await self.clock()
        self.dut.rst_n.value = 1
        await self.clock()

    async def init_regs(self, val=0):
        self.set(rf_val=val)
        await Timer(1, "ps")
        self.set(rf_init=1)
        await Timer(1, "ps")
        self.set(rf_init=0)


def model_image(src, profile="g1"):
    s = TiaSystem(profile=profile)
    img = s.load(src)
    assert not img.errors, [str(e) for e in img.errors]
    return img
