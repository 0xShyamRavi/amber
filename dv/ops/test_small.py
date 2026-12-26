"""Table FSM (V-57) and matcher (V-59) on the RTL, with the checks of checks_small.py. The matcher is not rebuilt yet: the adapter
writes its present settings layout, em stays 0, and a chained unit gets its predecessor's strobe (D22)."""
import cocotb
from cocotb.triggers import Timer
import checks_small as C
from tfp_lib import u as val


class Unit:
    lat = 1                                                    # matcher: match comes 2 clocks after the strobe

    def __init__(self, dut): self.d = dut

    async def edge(self, **k):
        d = self.d
        for n, v in {"we": 0, "f_in": 0, "m_din": 0, "m_stb": 0, **k}.items(): getattr(d, n).value = v
        d.clk.value = 0; await Timer(5, "ns"); d.clk.value = 1; await Timer(5, "ns")

    async def write(self, a, v): await self.edge(we=8, addr=a, wdata=v); await self.edge(addr=a, wdata=v)

    async def cfg(self, words, table=None):
        self.d.rst_n.value = 0; self.d.addr.value = 0; self.d.wdata.value = 0; await self.edge()
        if table:
            for e, v in enumerate(table): await self.edge(we=16, addr=e, wdata=v); await self.edge(addr=e, wdata=v)
            await self.write(0, words[0])
        else:
            for k, w in words.items():
                assert w[4] < 2, "em is not built"
                for a, v in {**w, 4: w[4] << 4}.items(): await self.edge(we=1 << k, addr=a, wdata=v); await self.edge(addr=a, wdata=v)
        await self.edge(); self.d.rst_n.value = 1

    async def clock(self, code=0, dwell=0, din=(0, 0, 0), stb=(0, 0, 0)):
        b = lambda x: sum(v << k for k, v in enumerate(x)); l = lambda h: [val(h) >> k & 1 for k in range(3)]
        await self.edge(f_in=dwell << 3 | code, m_din=b(din), m_stb=b(stb)); o = val(self.d.f_o) if self.fsm else 0
        return {"out": o & 15, "ev0": o >> 4} if self.fsm else {"match": l(self.d.match), "ev0": l(self.d.m_ev)}

    fsm = False


async def go(dut, f, fsm=False, lat=1):
    x = Unit(dut); x.fsm, x.lat = fsm, lat; await f(x)


@cocotb.test()
async def v57_fsm_walk(dut): await go(dut, C.fsm_walk, True)


@cocotb.test()
async def v57_fsm_restart(dut): await go(dut, C.fsm_restart, True)


@cocotb.test()
async def v59_match_masks(dut): await go(dut, C.match_masks)


@cocotb.test()
async def v59_match_chain(dut): await go(dut, C.match_chain)


@cocotb.test()
async def v59_match_uses(dut): await go(dut, C.match_uses)


@cocotb.test()
async def v59_match_latency(dut):
    """Datasheet 2, rule 2: inputs read in clock t, result on the outputs in clock t + 1."""
    await go(dut, C.match_uses, lat=0)
