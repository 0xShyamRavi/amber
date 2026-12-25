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
GPIO = 0x900             # six words, 4 bits per pin
PIN_SETCLR = 0x907
CODEC = 0x908
CTRL = 0x910
READBACK = 0x920
MATCHER = 0xA00 + 16 * 19
CTRL_HALT = 1 << 2
QUIESCED = 1 << 17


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

    async def write(self, addr, data):
        await self.frame([0x10 | addr >> 8, addr & 0xFF, 7, *data.to_bytes(8, "little")])

    async def read(self, addr):
        rx = await self.frame([0x20 | addr >> 8, addr & 0xFF, 7] + [0] * 9)
        return int.from_bytes(bytes(rx[4:]), "little")


async def start(dut):
    """Reset, halt the engine, and put every pin in its plain state."""
    cocotb.start_soon(Clock(dut.clk, CLK_PS, "ps").start())
    dut.ena.value = 1
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    host = Host(dut)
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 20)
    await host.write(CTRL, CTRL_HALT)
    for i in range(6):
        await host.write(GPIO + i, 0)
    for addr in (CODEC, CODEC + 1, PIN_SETCLR):
        await host.write(addr, 0)
    return host


@cocotb.test()
async def test_halt_and_status(dut):
    """The engine acknowledges a halt request, and the status word reports it."""
    host = await start(dut)
    status = await host.read(READBACK)
    assert status & 0x1FF == CTRL_HALT, hex(status)
    assert status & QUIESCED, hex(status)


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
    """Each matcher's tag (a config value) reads back at its documented place in word 5."""
    host = await start(dut)
    tags = (0x9, 0x6, 0xD)
    for i, tag in enumerate(tags):
        await host.write(MATCHER + 16 * i + 4, tag)
    word = await host.read(READBACK + 5)
    got = tuple(word >> (26 + 4 * i) & 0xF for i in range(3))
    assert got == tags, f"word 5 = {word:016x}: tags {got}, expected {tags}"
