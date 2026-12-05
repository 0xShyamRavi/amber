<!---

This file is used to generate your project datasheet. Please fill in the information below and delete any unused
sections.

You can also include images in this folder and reference them in the markdown. Each image must be less than
512 kb in size, and the combined size of all images must be less than 1 MB.
-->

## How it works

Placeholder design used to validate the Tiny Tapeout build flow. An 8-bit synchronous counter drives `uo_out`.
When `ui_in[0]` (COUNT_EN) is high the counter increments each clock. When `ui_in[1]` (LOAD) is high the counter
is loaded from `uio_in` (LOAD has priority over COUNT_EN). `rst_n` clears the counter to 0.

## How to test

Hold `rst_n` low for a few cycles, then release it. Set `ui_in[0]` high and observe `uo_out` count up.
Put a value on `uio_in` and pulse `ui_in[1]` to load it.

## External hardware

None.
