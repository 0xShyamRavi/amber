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
`ifdef GATES
  // The gate-level netlist on the same pins. Every output is compared 4 ns before and after each rising clock edge and must match;
  // a difference that is gone 1 ns later does not count (an SCK edge at that moment). `cmp` is set after the load: before it, X is right.
  wire [7:0] g_uo, g_out, g_oe;
  amber_gates gl (.ui_in(ui_in), .uo_out(g_uo), .uio_in(uio_in), .uio_out(g_out), .uio_oe(g_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
  reg cmp = 0; integer n_cmp = 0, n_bad = 0, n_x = 0;
  wire [23:0] a = {uo_out, uio_out, uio_oe}, b = {g_uo, g_out, g_oe};
  task look; begin
    if (a !== b) #1;
    if (cmp && rst_n) begin
      n_cmp = n_cmp + 1; if (^a === 1'bx) n_x = n_x + 1;
      if (a !== b) begin n_bad = n_bad + 1; if (n_bad < 6) $display("GATES DIFFER at %0t: RTL %b gates %b", $time, a, b); end
    end
  end endtask
  always @(posedge clk) begin #4 look; end
  always @(negedge clk) begin #4 look; end
`endif
`ifdef DUMP
  initial begin $dumpfile(`DUMP); $dumpvars(0, soc_top); end
`endif
endmodule
