// R2 smoke test: pass-through, USB line-state decode and drive (FS and LS), SE0 events, Ethernet TD.
module tb_pair_codec;
  reg clk = 0, rst_n = 0, we = 0; reg [15:0] d = 0;
  reg [1:0] rb = 0, xv = 0, xo = 0; reg rd = 0, tx_en = 0, tx_d = 0, tx_se0 = 0;
  wire [1:0] p_val, p_oe; wire rx_d, rx_se0, act; wire [2:0] ev;
  // codec on: controls come from the pair's columns (tx_d = OUT0, tx_se0 = OUT1, tx_en = OE0)
  wire [1:0] x_val = act ? {tx_se0, tx_d} : xv, x_oe = act ? {1'b0, tx_en} : xo;
  always #5 clk = ~clk;
  pair_codec dut (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_wdata(d), .rb(rb), .rd(rd), .x_val(x_val), .x_oe(x_oe),
    .p_val(p_val), .p_oe(p_oe), .active(act), .rx_d(rx_d), .rx_se0(rx_se0), .ev(ev));
  integer err = 0, n0, n1;
  task wr(input [15:0] dd); begin @(negedge clk); d = dd; we = 1; @(negedge clk); we = 0; repeat (2) @(negedge clk); end endtask
  task chk(input c, input [127:0] m); if (!c) begin $display("FAIL %0s", m); err = err + 1; end endtask
  initial begin
    repeat (3) @(negedge clk); rst_n = 1;
    xv = 2'b10; xo = 2'b01; repeat (2) @(negedge clk);
    chk(p_val == 2'b10 && p_oe == 2'b01, "pass-through");
    wr(16'd1);                                       // USB full speed
    rb = 2'b01; repeat (2) @(negedge clk); chk(rx_d == 1 && rx_se0 == 0, "FS J");
    rb = 2'b10; repeat (2) @(negedge clk); chk(rx_d == 0, "FS K");
    n0 = 0; n1 = 0;
    fork
      begin rb = 2'b00; repeat (3) @(negedge clk); rb = 2'b01; end
      begin repeat (8) begin @(posedge clk); #1 if (ev[0]) n0 = n0 + 1; if (ev[1]) n1 = n1 + 1; end end
    join
    chk(n0 == 1 && n1 == 1, "SE0 rise/fall events");
    n0 = 0;
    fork
      begin rb = 2'b11; repeat (5) @(negedge clk); rb = 2'b01; end
      repeat (8) begin @(posedge clk); if (ev[2]) n0 = n0 + 1; end
    join
    chk(n0 == 1, "SE1 is one event");
    tx_en = 1; tx_d = 1; repeat (2) @(negedge clk); chk(p_val == 2'b01 && p_oe == 2'b11, "FS drive J");
    tx_se0 = 1; repeat (2) @(negedge clk); chk(p_val == 2'b00, "drive SE0");
    tx_se0 = 0; tx_en = 0; repeat (2) @(negedge clk); chk(p_oe == 2'b00, "release");
    wr(16'd5);                                       // USB low speed: J is D-
    rb = 2'b10; repeat (2) @(negedge clk); chk(rx_d == 1, "LS J");
    tx_en = 1; tx_d = 1; repeat (2) @(negedge clk); chk(p_val == 2'b10, "LS drive J");
    wr(16'd2); tx_en = 1; tx_d = 1;                  // Ethernet TD
    repeat (2) @(negedge clk); chk(p_val == 2'b01 && p_oe == 2'b11, "TD+ high");
    tx_d = 0; repeat (2) @(negedge clk); chk(p_val == 2'b10, "TD- high");
    tx_en = 0; repeat (2) @(negedge clk); chk(p_val == 2'b00 && p_oe == 2'b11, "TD idle");
    rd = 1; repeat (2) @(negedge clk); chk(rx_d == 1, "RD");
    if (err == 0) $display("PASS tb_pair_codec"); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
