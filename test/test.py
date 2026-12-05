# SPDX-FileCopyrightText: © 2024 Tiny Tapeout
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge


async def reset(dut):
    clock = Clock(dut.clk, 10, unit="us")
    cocotb.start_soon(clock.start())
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 5)
    dut.rst_n.value = 1
    await FallingEdge(dut.clk)


@cocotb.test()
async def test_reset_and_hold(dut):
    await reset(dut)
    assert int(dut.uo_out.value) == 0
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    assert int(dut.uo_out.value) == 0, "counter must hold when COUNT_EN=0"
    assert int(dut.uio_oe.value) == 0


@cocotb.test()
async def test_count_and_wrap(dut):
    await reset(dut)
    dut.ui_in.value = 0b01  # COUNT_EN
    for expected in range(1, 300):
        await FallingEdge(dut.clk)
        assert int(dut.uo_out.value) == expected % 256, f"cycle {expected}"


@cocotb.test()
async def test_load(dut):
    await reset(dut)
    dut.uio_in.value = 0xA5
    dut.ui_in.value = 0b11  # LOAD has priority over COUNT_EN
    await FallingEdge(dut.clk)
    assert int(dut.uo_out.value) == 0xA5
    dut.ui_in.value = 0b01
    await FallingEdge(dut.clk)
    assert int(dut.uo_out.value) == 0xA6
