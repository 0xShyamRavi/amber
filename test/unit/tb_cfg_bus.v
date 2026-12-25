// R3 smoke test: one-hot registered enables per region, shared address/data, PIPE latency, read-back.
module tb_cfg_bus;
  parameter PIPE = 0;
  reg clk = 0, rst_n = 0, we = 0, re = 0; reg [11:0] a = 0; reg [63:0] d = 0;
  wire [63:0] rdata; wire [3:0] wen; wire [10:0] ba; wire [63:0] bd;
  reg [4*64-1:0] rw = {64'hd, 64'hc, 64'hb, 64'ha};
  always #5 clk = ~clk;
  cfg_bus #(.NB(4), .PIPE(PIPE)) dut (.clk(clk), .rst_n(rst_n), .h_we(we), .h_re(re), .h_addr(a), .h_wdata(d),
    .h_rdata(rdata), .we(wen), .addr(ba), .wdata(bd), .rd_words(rw));
  integer err = 0, i, lat;
  reg [11:0] ta [0:4]; reg [3:0] tw [0:4];
  initial begin
    ta[0] = 12'h723; tw[0] = 4'b0001; ta[1] = 12'h855; tw[1] = 4'b0010; ta[2] = 12'h90f; tw[2] = 4'b0100;
    ta[3] = 12'ha0f; tw[3] = 4'b1000; ta[4] = 12'hb00; tw[4] = 4'b0000;
    repeat (3) @(negedge clk); rst_n = 1;
    for (i = 0; i < 5; i = i + 1) begin
      @(negedge clk); a = ta[i]; d = {52'h0, ta[i]}; we = 1; @(negedge clk); we = 0;
      lat = 1;
      while (wen == 0 && lat < 6) begin @(negedge clk); lat = lat + 1; end
      if (tw[i] != 0 && (wen != tw[i] || ba != ta[i][10:0] || bd[11:0] != ta[i] || lat != 1 + PIPE)) begin
        $display("FAIL addr %h: we %b ba %h lat %0d", ta[i], wen, ba, lat); err = err + 1; end
      if (tw[i] == 0 && wen != 0) begin $display("FAIL unmapped addr %h enabled %b", ta[i], wen); err = err + 1; end
      repeat (3) @(negedge clk);
    end
    for (i = 0; i < 4; i = i + 1) begin
      @(negedge clk); a = 12'h920 + i; re = 1; @(negedge clk); re = 0; @(negedge clk);
      if (rdata != 64'ha + i) begin $display("FAIL read-back %0d: %h", i, rdata); err = err + 1; end
    end
    if (err == 0) $display("PASS tb_cfg_bus PIPE=%0d", PIPE); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
