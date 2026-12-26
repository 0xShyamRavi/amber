"""Tests that need only the pins, for the gate-level netlist (run.py --gates). soc_top.v compares all outputs of the netlist with the
RTL. The configuration is random over the whole address map, so that a setting that synthesis lost shows as a difference."""
import os
import cocotb
from cocotb.triggers import Timer
from host import CLR, GUARD, HALT, PINS, RUN, Host, rng
from progen import TIA2, program
from tfp_lib import u

AREAS = ((0x580, 16, 5), (0x800, 58, 8), (0x880, 64, 16), (0x8C0, 1, 16), (0x8C8, 7, 16), (0x8D0, 2, 16), (0x900, 8, 16), (0x908, 2, 16), (0xA00, 352, 16))


async def stir(h, r, clocks):
    """Random pins on both ports, host pushes, pops, status and read-back at the same time."""
    top = h.top; stop = [0]
    async def pins():
        while not stop[0]:
            h.pins = r.getrandbits(5); h.drive(); top.uio_in.value = r.getrandbits(8); await h.clocks(r.choice((1, 1, 2, 3, 7, 20)))
    job = cocotb.start_soon(pins()); t = 0
    while t < clocks:
        k = r.randrange(6); a = u(top.n_cmp)
        if k < 2: await h.push(r.randrange(4), r.randrange(16), [r.randrange(256) for _ in range(r.randrange(1, 9))])
        elif k == 2: await h.pop(r.randrange(8), r.randrange(1, 9))
        elif k == 3: await h.status()
        else: await h.read(0x920, 8)
        t += (u(top.n_cmp) - a) // 2
    stop[0] = 1; await job


@cocotb.test()
async def gates_random(top):
    r = rng("gates" + os.environ.get("FIRST", "")); h = Host(top, 15.0, r)
    for n in range(int(os.environ.get("ROUNDS", 2))):
        cfg = {b + i: r.getrandbits(w) for b, k, w in AREAS for i in range(k)}
        await h.load(program(r, 0), cfg, profile="spec" if TIA2 else "g1"); h.speed(10.0); await stir(h, r, 3000)
        await h.ctrl(GUARD | PINS | HALT | RUN); await h.clocks(50); await h.ctrl(GUARD | PINS | RUN | CLR); await stir(h, r, 500)
        top._log.info(f"RESULT round {n}: {u(top.n_cmp)} comparisons, {u(top.n_bad)} differences, {u(top.n_x)} with X in the RTL")
        assert not u(top.n_bad)
