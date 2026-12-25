// DV top for tt_um_0xshyamravi_amber: pads, a gated 60 MHz clock, and a time stamp of the last MISO change.
module soc_top;
  reg clk = 0, run = 1, rst_n = 0;
  reg  [7:0] ui_in = 8'h02, uio_in = 0;       // CS_N high
  wire [7:0] uo_out, uio_out, uio_oe;
  always begin #8.333; if (run) clk = ~clk; end
  tt_um_0xshyamravi_amber dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
                               .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
  // longest delay from an SCK rise to a MISO change inside a frame, ps
  realtime t_rise = 0; integer miso_max = 0;
  always @(posedge ui_in[0]) t_rise = $realtime;
  always @(uo_out[7]) if (!ui_in[1] && t_rise > 0 && ($realtime - t_rise) * 1000 > miso_max)
    miso_max = ($realtime - t_rise) * 1000;
  always @(posedge ui_in[1]) t_rise = 0;
`ifdef DUMP
  initial begin $dumpfile(`DUMP); $dumpvars(0, soc_top); end
`endif
endmodule
