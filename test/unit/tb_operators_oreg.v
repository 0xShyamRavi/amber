// OREG=1 output = OREG=0 output delayed by exactly one clock, for op_run, op_glue
// (LOC, 6 cells) and op_lin, under the same random config writes and random inputs (flop config storage,
// LATCH=0, so both copies see identical config every clock).
module tb_operators_oreg;
  reg clk = 0, rst_n = 0;
  always #5 clk = ~clk;
  reg we = 0; reg [3:0] a = 0; reg [15:0] d = 0;
  reg [1:0] rs; reg [11:0] gs; reg [2:0] ls;
  wire [1:0] r0, r1; wire [5:0] g0, g1; wire l0, l1; wire [1:0] re0, re1; wire le0, le1;
  op_run  #(.FULL(1), .LATCH(0), .OREG(0)) ur0 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .sin(rs), .sout(r0), .ev(re0));
  op_run  #(.FULL(1), .LATCH(0), .OREG(1)) ur1 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .sin(rs), .sout(r1), .ev(re1));
  op_glue #(.NC(6), .LOC(1), .FULL(1), .LATCH(0), .OREG(0)) ug0 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .sin(gs), .sout(g0));
  op_glue #(.NC(6), .LOC(1), .FULL(1), .LATCH(0), .OREG(1)) ug1 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .sin(gs), .sout(g1));
  op_lin  #(.W(32), .FULL(1), .LATCH(0), .OREG(0)) ul0 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .sin(ls), .sout(l0), .ev(le0));
  op_lin  #(.W(32), .FULL(1), .LATCH(0), .OREG(1)) ul1 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .sin(ls), .sout(l1), .ev(le1));
  reg [1:0] r0d; reg [5:0] g0d; reg l0d;
  always @(posedge clk) begin r0d <= r0; g0d <= g0; l0d <= l0; end
  integer err = 0, n = 0, i, cyc;
  initial begin
    rs = 0; gs = 0; ls = 0;
    repeat (3) @(negedge clk); rst_n = 1;
    for (cyc = 0; cyc < 20000; cyc = cyc + 1) begin
      @(negedge clk);
      if (cyc > 1 && (r1 !== r0d || g1 !== g0d || l1 !== l0d)) begin
        if (err < 5) $display("FAIL cyc %0d: run %b/%b glue %b/%b lin %b/%b", cyc, r1, r0d, g1, g0d, l1, l0d);
        err = err + 1;
      end
      n = n + 1;
      // a config write every ~40 clocks, random inputs every clock
      we = ($random % 40) == 0; a = $random; d = $random;
      rs = $random; gs = $random; ls = $random;
    end
    if (err == 0) $display("PASS tb_operators_oreg (%0d clocks: run, glue LOC x6, linear)", n);
    else $display("FAIL tb_operators_oreg: %0d mismatching clocks", err);
    $finish;
  end
endmodule
