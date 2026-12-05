/*
 * Copyright (c) 2026 Shyam
 * SPDX-License-Identifier: Apache-2.0
 *
 * Placeholder design: 8-bit counter used to validate the Tiny Tapeout CI flow.
 */

`default_nettype none

module tt_um_0xshyamravi_amber (
    input  wire [7:0] ui_in,    // Dedicated inputs
    output wire [7:0] uo_out,   // Dedicated outputs
    input  wire [7:0] uio_in,   // IOs: Input path
    output wire [7:0] uio_out,  // IOs: Output path
    output wire [7:0] uio_oe,   // IOs: Enable path (active high: 0=input, 1=output)
    input  wire       ena,      // always 1 when the design is powered, so you can ignore it
    input  wire       clk,      // clock
    input  wire       rst_n     // reset_n - low to reset
);

  // ui_in[0] = count enable, ui_in[1] = synchronous load of uio_in
  wire       count_en = ui_in[0];
  wire       load     = ui_in[1];

  reg  [7:0] count;

  always @(posedge clk) begin
    if (!rst_n)
      count <= 8'd0;
    else if (load)
      count <= uio_in;
    else if (count_en)
      count <= count + 8'd1;
  end

  assign uo_out  = count;
  assign uio_out = 8'd0;
  assign uio_oe  = 8'd0;   // all bidirectional pins are inputs

  // List all unused inputs to prevent warnings
  wire _unused = &{ena, ui_in[7:2], 1'b0};

endmodule
