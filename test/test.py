# SPDX-FileCopyrightText: © 2026 Shyam Ravi
# SPDX-License-Identifier: Apache-2.0
"""Pin-level smoke tests for Amber. They use only the chip pins, so the same tests run on the RTL
and on the gate-level netlist. Register addresses: src/config/amber_cfg.v; SPI frames:
src/host_spi/host_spi.v."""

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, Timer

CLK_PS = 16_666          # 60 MHz
SCK_PS = 6 * CLK_PS      # host SPI bit time (the limit is 4 clocks)

XBAR = 0x800             # word n: source row of column n
LOCAL_MUX = 0x8C8        # 34 selects of 3 bits, packed into 16-bit words
GPIO = 0x900             # words 0-4: 4 bits per pin; word 6: uio output invert
PIN_SETCLR = 0x907
CODEC = 0x908
CTRL = 0x910
READBACK = 0x920
GLUE = 0xA00 + 16 * 15
# every configuration word outside the TIA: (first word, count)
CONFIG = ((XBAR, 58), (0x880, 65), (LOCAL_MUX, 10), (0x8F4, 1), (GPIO, 10), (0xA00, 22 * 16))
CTRL_SOFT_RESET, CTRL_HALT, CTRL_GUARD, CTRL_PINS = 1 << 1, 1 << 2, 1 << 8, 1 << 9
QUIESCED, GUARD_ERROR, PINS_ON = 1 << 17, 1 << 18, 1 << 19


class Host:
    """SPI mode 0 host on ui_in[2:0], reply on uo_out[7]."""

    def __init__(self, dut):
        self.dut, self.sck, self.cs_n, self.mosi, self.pins = dut, 0, 1, 0, 0
        self.drive()

    def drive(self):
        self.dut.ui_in.value = self.pins << 3 | self.mosi << 2 | self.cs_n << 1 | self.sck

    async def set_inputs(self, value):
        self.pins = value
        self.drive()
        await ClockCycles(self.dut.clk, 12)

    async def byte(self, tx):
        rx = 0
        for i in range(7, -1, -1):
            self.mosi, self.sck = tx >> i & 1, 0
            self.drive()
            await Timer(SCK_PS // 2, "ps")
            miso = self.dut.uo_out.value[7]   # the host samples as SCK rises
            rx = rx << 1 | (1 if str(miso) == "1" else 0)
            self.sck = 1
            self.drive()
            await Timer(SCK_PS // 2, "ps")
        self.sck = 0
        self.drive()
        return rx

    async def frame(self, tx):
        self.cs_n = 0
        self.drive()
        await Timer(SCK_PS, "ps")
        rx = [await self.byte(b) for b in tx]
        await Timer(SCK_PS // 2, "ps")
        self.cs_n = 1
        self.drive()
        await Timer(3 * SCK_PS, "ps")
        return rx

    async def write(self, addr, data, nbytes=8):
        await self.frame([0x10 | addr >> 8, addr & 0xFF, nbytes - 1, *data.to_bytes(nbytes, "little")])

    async def fill(self, addr, count):
        """Write 0 to `count` words in one frame."""
        await self.frame([0x10 | addr >> 8, addr & 0xFF, 1] + [0, 0] * count)

    async def read(self, addr):
        rx = await self.frame([0x20 | addr >> 8, addr & 0xFF, 7] + [0] * 9)
        return int.from_bytes(bytes(rx[4:]), "little")


async def start(dut):
    """Reset, halt the engine, clear the configuration, soft reset, then enable the pins. The TIA is never
    started, so its own words stay unwritten."""
    cocotb.start_soon(Clock(dut.clk, CLK_PS, "ps").start())
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    host = Host(dut)
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 20)
    assert dut.uio_oe.value.to_unsigned() == 0 and dut.uo_out.value.to_unsigned() & 0x7F == 0, "pins driven after reset"
    await host.write(CTRL, CTRL_HALT | CTRL_GUARD)
    for first, count in CONFIG:
        await host.fill(first, count)
    # soft reset: keeps the configuration, clears what ran on random settings
    await host.write(CTRL, CTRL_HALT | CTRL_GUARD | CTRL_SOFT_RESET, nbytes=2)
    await ClockCycles(dut.clk, 16)
    await host.frame([0x60, 0x00, 0xFF])           # interrupts: mask all, clear all
    await host.write(CTRL, CTRL_HALT | CTRL_GUARD | CTRL_PINS)
    return host


@cocotb.test()
async def test_halt_and_status(dut):
    """The engine acknowledges a halt request, and the status word reports it."""
    host = await start(dut)
    status = await host.read(READBACK)
    assert status & 0x1FF == CTRL_HALT | CTRL_GUARD, hex(status)
    assert status & QUIESCED and status & PINS_ON and not status & GUARD_ERROR, hex(status)


@cocotb.test()
async def test_gpio_readback(dut):
    """Raw input pins read back over SPI."""
    host = await start(dut)
    for pattern in (0b10101, 0b01010, 0):
        await host.set_inputs(pattern)
        assert await host.read(READBACK + 3) & 0x1F == pattern


@cocotb.test()
async def test_crossbar_pin_to_pin(dut):
    """Every general input reaches output pins through the crossbar."""
    host = await start(dut)
    for col in range(7):
        await host.write(XBAR + col, col % 5)
    for pattern in (0b00001, 0b00010, 0b00100, 0b01000, 0b10000, 0b11111, 0):
        await host.set_inputs(pattern)
        want = sum((pattern >> (col % 5) & 1) << col for col in range(7))
        got = dut.uo_out.value.to_unsigned() & 0x7F
        assert got == want, f"inputs {pattern:05b}: outputs {got:07b}, expected {want:07b}"


@cocotb.test()
async def test_readback_alignment(dut):
    """The glue outputs read back at their documented place in word 5, and the free bits read 0."""
    host = await start(dut)
    for pattern in (0b101001, 0b010110):
        for cell in range(6):
            await host.write(GLUE + 2 * cell, 0xFFFF * (pattern >> cell & 1))      # constant output
        word = await host.read(READBACK + 5)
        assert word >> 8 & 0x3F == pattern and word >> 26 & 0xFFF == 0, f"word 5 = {word:016x}"


@cocotb.test()
async def test_local_muxes(dut):
    """The local input muxes take their selects over SPI: glue cell g passes its mux input to uo_out[g],
    and the select picks one of two spill columns, fed by ui_in[3] and ui_in[4]."""
    host = await start(dut)
    muxes = (4, 9, 14, 19, 31, 32)                 # input b of glue cells 0-5
    for g in range(6):
        cluster = min(g, 4)                        # cells 4 and 5 share the control cluster's columns
        await host.write(XBAR + 33 + g, 0)         # input a: any known value
        await host.write(XBAR + 48 + 2 * cluster, 0)
        await host.write(XBAR + 49 + 2 * cluster, 1)
        await host.write(XBAR + g, 27 + g)

    async def select(values):
        packed = sum(v << 3 * m for m, v in zip(muxes, values))
        for word in range(7):
            await host.write(LOCAL_MUX + word, packed >> 16 * word & 0xFFFF)

    await select([2] * 6)
    for g in range(6):
        await host.write(GLUE + 2 * g, 0xF0F0)     # out = b
        await host.write(GLUE + 2 * g + 1, 0)
    for values in ([2, 3, 2, 3, 2, 3], [3, 2, 3, 2, 3, 2], [3] * 6, [2] * 6):
        await select(values)
        for pattern in (0b01, 0b10, 0b00):
            await host.set_inputs(pattern)
            want = sum((pattern >> v - 2 & 1) << g for g, v in enumerate(values))
            got = dut.uo_out.value.to_unsigned() & 0x3F
            assert got == want, f"selects {values}, inputs {pattern:02b}: outputs {got:06b}, expected {want:06b}"
