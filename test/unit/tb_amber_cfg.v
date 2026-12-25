// R3 map check: every mapped address enables exactly its region; unmapped addresses enable none.
module tb_amber_cfg;
  reg clk = 0, rst_n = 0, we = 0; reg [11:0] a = 0;
  wire [63:0] rdata; wire [32:0] wen; wire [10:0] ba; wire [63:0] bd;
  always #5 clk = ~clk;
  amber_cfg dut (.clk(clk), .rst_n(rst_n), .h_we(we), .h_re(1'b0), .h_addr(a), .h_wdata(64'd0), .h_rdata(rdata),
    .we(wen), .addr(ba), .wdata(bd), .rd_words(512'd0));
  function integer region(input [11:0] x); begin
    region = -1;
    if (x < 12'h800) region = 0; else if (x < 12'h880) region = 1; else if (x < 12'h8C0) region = 2;
    else if (x < 12'h8C4) region = 3; else if (x >= 12'h8C8 && x < 12'h8D0) region = 4;
    else if (x >= 12'h8D0 && x < 12'h8D2) region = 5; else if (x >= 12'h8E0 && x < 12'h900) region = 6;
    else if (x >= 12'h900 && x < 12'h908) region = 7; else if (x == 12'h908) region = 8; else if (x == 12'h909) region = 9;
    else if (x == 12'h910) region = 10; else if (x >= 12'hA00 && x < 12'hA00 + 16 * 22) region = 11 + (x - 12'hA00) / 16;
  end endfunction
  integer err = 0, i, r;
  initial begin
    repeat (2) @(negedge clk); rst_n = 1;
    for (i = 0; i < 4096; i = i + 1) begin
      @(negedge clk); a = i; we = 1; @(negedge clk); we = 0;
      r = region(i);
      if ((r < 0 && wen != 0) || (r >= 0 && wen != (33'd1 << r))) begin
        if (err < 5) $display("FAIL %h: region %0d we %b", i[11:0], r, wen); err = err + 1; end
    end
    if (err == 0) $display("PASS tb_amber_cfg (4096 addresses)"); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
