// op_serdes: a transmitter wired to a receiver, with worked values: framing, entry order of long words, tags,
// errors, word counter, abort, idle level.
`timescale 1ns/1ps
module tb_op_serdes;
  parameter LATCH = 2;
  reg clk = 0, rst_n = 0, we_t = 0, we_r = 0, ctl = 0, flip = 0, en = 1, gone_en = 1;
  reg [3:0] a = 0; reg [15:0] d = 0;
  integer per = 4, tc = 0, err = 0, i;
  reg tick = 0;
  always #5 clk = ~clk;
  always @(negedge clk) begin tc = tc + 1; tick = tc % per == 0; end

  // transmitter with a FIFO in front, receiver with a FIFO behind
  reg [11:0] tf [0:63], rf [0:63]; integer tw = 0, tr = 0, rw = 0;
  wire [2:0] to, ro; wire [1:0] te, re; wire take, push, lost; wire [11:0] ent;
  op_serdes #(.LATCH(LATCH)) tx (.clk(clk), .rst_n(rst_n), .cfg_we(we_t), .cfg_addr(a), .cfg_wdata(d), .sin({ctl, tick, 1'b0}),
    .sout(to), .ev(te), .tx_word(tf[tr % 64]), .tx_valid(tr != tw), .tx_take(take), .rx_en(1'b0), .rx_gone(1'b0),
    .rx_push(), .rx_entry(), .rx_lost());
  reg tick_d = 0; always @(posedge clk) tick_d <= tick;                    // the receiver samples each bit one clock after its launch
  op_serdes #(.LATCH(LATCH)) rx (.clk(clk), .rst_n(rst_n), .cfg_we(we_r), .cfg_addr(a), .cfg_wdata(d),
    .sin({to[2], tick_d, to[0] ^ flip}), .sout(ro), .ev(re), .tx_word(12'd0), .tx_valid(1'b0), .tx_take(),
    .rx_en(en), .rx_gone(push && gone_en), .rx_push(push), .rx_entry(ent), .rx_lost(lost));
  integer nt0 = 0, nt1 = 0, nr0 = 0, nr1 = 0, nlost = 0, nb = 0;
  reg [63:0] bits = 0;                                                     // data bits on the line, newest at 0
  always @(posedge clk) if (rst_n) begin
    if (take) tr <= tr + 1;
    if (push && gone_en) begin rf[rw % 64] <= ent; rw <= rw + 1; end
    nt0 <= nt0 + te[0]; nt1 <= nt1 + te[1]; nr0 <= nr0 + re[0]; nr1 <= nr1 + re[1]; nlost <= nlost + lost;
    if (to[1]) begin bits <= {bits[62:0], to[0]}; nb <= nb + 1; end
  end
  task chk(input [319:0] m, input [63:0] got, input [63:0] want);
    if (got !== want) begin $display("FAIL %0s: got %0h want %0h", m, got, want); err = err + 1; end endtask
  task wr(input t, input r, input [3:0] aa, input [15:0] dd);
    begin @(negedge clk); a = aa; d = dd; we_t = t; we_r = r; @(negedge clk); we_t = 0; we_r = 0; @(negedge clk); end endtask
  task send(input [11:0] e); begin tf[tw % 64] = e; tw = tw + 1; end endtask
  task go(input integer n); repeat (n) @(negedge clk); endtask
  // both ends get the same frame; the transmitter's start / the receiver's start and tag mode differ
  task cfg(input [4:0] lm1, input msb, input hb, input [15:0] w1, input [1:0] ts, input [6:0] rw2, input [7:0] nw);
    begin
      wr(1, 1, 1, w1); wr(1, 0, 2, ts); wr(0, 1, 2, rw2); wr(1, 1, 3, nw);
      wr(1, 0, 0, {8'd0, hb, 1'b1, msb, lm1}); wr(0, 1, 0, {8'd0, hb, 1'b0, msb, lm1}); go(4);
      nt0 = 0; nt1 = 0; nr0 = 0; nr1 = 0; nlost = 0; bits = 0; nb = 0; rw = 0; tr = tw;
    end endtask
  // {pmode, sufval, nsuf, preval, npre}
  localparam UART_E = {3'd0, 3'd1, 1'b1, 4'd1, 1'b0, 4'd1}, UART_O = {3'd0, 3'd2, 1'b1, 4'd1, 1'b0, 4'd1}, PLAIN = 16'd0;
  initial begin
    go(3); rst_n = 1;
    // UART 8E1: 0xA5 (even parity 0), 0x92 (parity 1), LSB first, receiver started by the start bit
    cfg(7, 0, 0, UART_E, 0, 7'd3, 0); send(12'h0A5); send(12'h092); go(120);
    chk("uart words", {rf[1], rf[0]}, {12'h892, 12'h8A5}); chk("uart count", rw, 2); chk("uart events", {nt0[7:0], nr0[7:0], nr1[7:0]}, 24'h020200);
    chk("uart line", bits[15:0], 16'hA549); chk("uart idle level", to[0], 1);
    // a wrong parity setting at the receiver: tag perr and ev1
    wr(0, 1, 1, UART_O); wr(0, 1, 0, 16'd7); go(4); rw = 0; nr1 = 0; send(12'h0A5); go(60);
    chk("parity error", {nr1[3:0], rf[0]}, {4'd1, 12'hAA5});
    // a flipped stop bit: tag ferr
    wr(0, 1, 1, UART_E); wr(0, 1, 0, 16'd7); go(4); rw = 0; nr1 = 0; send(12'h0A5); wait (rx.st == 3'd4); flip = 1; go(5); flip = 0; go(60);
    chk("framing error", {nr1[3:0], rf[0]}, {4'd1, 12'h9A5});
    // SPI, MSB first, burst: the receiver starts when the transmitter gets active; first tag on the first word only
    cfg(7, 1, 0, PLAIN, 0, 7'd1, 0); send(12'h081); send(12'h03C); send(12'h0F0); go(110);
    chk("spi words", {rf[2], rf[1], rf[0]}, {12'h0F0, 12'h03C, 12'h881}); chk("spi line", bits[23:0], 24'h813CF0); chk("spi gapless", nb, 24);
    // word counter: ev0 on every third word
    cfg(7, 1, 0, PLAIN, 0, 7'd1, 2); for (i = 0; i < 7; i = i + 1) send(i); go(240);
    chk("word counter", {nt0[7:0], nr0[7:0]}, 16'h0202); chk("all words stored", rw, 7);
    // 12 bits: the tag nibble carries bits 11:8
    cfg(11, 1, 0, PLAIN, 0, 7'd1, 0); send(12'hC35); go(70); chk("12 bits", rf[0], 12'hC35); chk("12 bits line", bits[11:0], 12'hC35);
    // 16 bits MSB first: 0x1234 is the entries 0x12, 0x34 (marked as last)
    cfg(15, 1, 0, PLAIN, 0, 7'd1, 0); send(12'h012); send(12'h034); go(90);
    chk("16 bits", {rf[1], rf[0]}, {12'h834, 12'h012}); chk("16 bits line", bits[15:0], 16'h1234); chk("16 bits: one word", {nt0[7:0], nr0[7:0]}, 16'h0101);
    // 13 bits LSB first: 8 bits, then 5 right-aligned
    cfg(12, 0, 0, PLAIN, 0, 7'd1, 0); send(12'h001); send(12'h0F3); go(80);
    chk("13 bits", {rf[1], rf[0]}, {12'h813, 12'h001}); chk("13 bits line", bits[12:0], {8'h80, 5'b11001});
    // 32 bits with parity, half-bit ticks
    cfg(31, 1, 1, UART_E, 0, 7'd3, 0); send(12'h0DE); send(12'h0AD); send(12'h0BE); send(12'h0EF); go(420);
    chk("32 bits", {rf[3], rf[2], rf[1], rf[0]}, {12'h8EF, 12'h0BE, 12'h0AD, 12'h0DE}); chk("32 bits errors", nr1, 0);
    // 17 bits back to back as a burst: the last entry holds one bit, the next word must not repeat it
    cfg(16, 1, 0, PLAIN, 1, 7'd0, 0); for (i = 0; i < 6; i = i + 1) send(12'h010 + i); go(2); ctl = 1; go(2); ctl = 0; go(170);
    chk("17 bits line", bits[33:0], {8'h10, 8'h11, 1'b0, 8'h13, 8'h14, 1'b1}); chk("17 bits events", {nt0[7:0], nt1[7:0]}, 16'h0200);
    // the second entry is missing: underrun, back to idle
    cfg(15, 1, 0, UART_E, 0, 7'd3, 0); send(12'h0FF); go(80); chk("underrun", {nt0[7:0], nt1[7:0]}, 16'h0001); chk("underrun idle", to, 3'b001);
    // a start edge with nothing to send
    cfg(7, 1, 0, PLAIN, 1, 7'd0, 0); ctl = 1; go(4); ctl = 0; chk("empty start", nt1, 1);
    // abort on the ctl fall: the frame stops, the line returns to sufval
    cfg(7, 1, 0, UART_E, 2'd1, 7'd3, 0); wr(1, 0, 2, 16'd9); send(12'h000); ctl = 1; go(20); chk("busy", to[2], 1); ctl = 0; go(1);
    chk("aborted", to, 3'b001); go(60); chk("no word", nt0, 0);
    // overrun: nothing is taken, the first entry stays
    cfg(7, 1, 0, PLAIN, 0, 7'd1, 0); gone_en = 0; send(12'h011); send(12'h022); go(90);
    chk("overrun", {nr1[3:0], nlost[3:0]}, 8'h11); chk("first entry kept", ent, 12'h811); gone_en = 1; go(2); chk("taken", {push, rw[3:0]}, 5'h01);
    // before the start nothing is pushed
    cfg(7, 1, 0, PLAIN, 0, 7'd1, 0); en = 0; send(12'h011); go(60); chk("not enabled", {rw[3:0], nlost[3:0]}, 0); en = 1;
    // the idle level follows sufval without a tick
    per = 100000; wr(1, 0, 1, 16'd0); wr(1, 0, 0, 16'h0047); chk("idle low without a tick", to[0], 0);
    wr(1, 0, 1, 16'h0200); wr(1, 0, 0, 16'h0047); chk("idle high without a tick", to[0], 1);
    if (err == 0) $display("PASS tb_op_serdes"); else $display("FAIL tb_op_serdes: %0d errors", err);
    $finish;
  end
endmodule
