// E1 self-check: mode-0 SPI controller at SCK_NS period (default 66.7 ns = 15 MHz, 4 clocks/bit).
`timescale 1ns/1ps
module tb_host_spi;
  parameter NP = 8;
  parameter real SCK_NS = 66.7;
  reg clk = 0, rst_n = 0, sck = 0, cs_n = 1, mosi = 0;
  always #8.333 clk = ~clk;
  wire miso, miso_oe, cfg_we, cfg_re, irq; wire [11:0] cfg_addr; wire [63:0] cfg_wdata;
  reg [63:0] cfg_rdata = 0;
  wire [NP-1:0] push, pop; wire [11:0] push_data;
  reg [NP-1:0] push_ready = 0, full = 0, empty = {NP{1'b1}};
  reg [NP*12-1:0] pop_data = 0;
  reg [7:0] irq_src = 0;
  host_spi #(.NP(NP)) dut (.clk(clk), .rst_n(rst_n), .sck(sck), .cs_n(cs_n), .mosi(mosi), .miso(miso),
    .miso_oe(miso_oe), .cfg_we(cfg_we), .cfg_re(cfg_re), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata),
    .cfg_rdata(cfg_rdata), .push(push), .push_data(push_data), .push_ready(push_ready), .full(full),
    .pop(pop), .pop_data(pop_data), .empty(empty), .irq_src(irq_src), .irq(irq));
  integer errors = 0;
  task check(input [255:0] what, input [63:0] got, input [63:0] want);
    if (got !== want) begin $display("FAIL %0s: got %h want %h", what, got, want); errors = errors + 1; end
  endtask
  // ---- SPI controller ----
  reg [7:0] rxb;
  task xfer(input [7:0] tb_, output [7:0] r);
    integer k;
    begin
      for (k = 7; k >= 0; k = k - 1) begin
        mosi = tb_[k]; #(SCK_NS / 2);
        sck = 1; r[k] = miso; #(SCK_NS / 2);
        sck = 0;
      end
    end
  endtask
  task cs_lo; begin cs_n = 0; #(SCK_NS); end endtask
  task cs_hi; begin #(SCK_NS / 2); cs_n = 1; #(SCK_NS * 2); end endtask
  // ---- cfg model: log writes, read data = f(addr), latency 2 ----
  reg [11:0] wa [0:15]; reg [63:0] wd [0:15]; integer nw = 0;
  reg [11:0] ra1, ra2;
  always @(posedge clk) begin
    if (cfg_we) begin wa[nw] <= cfg_addr; wd[nw] <= cfg_wdata; nw <= nw + 1; end
    ra1 <= cfg_addr; ra2 <= ra1;
    if (cfg_re) cfg_rdata <= 64'hx;
  end
  reg re1, re2;
  always @(posedge clk) begin re1 <= cfg_re; re2 <= re1; if (re1) cfg_rdata <= {4{ra1, 4'hC}}; end
  // ---- FIFO models: push accepted after 2 clocks; port 2 pop queue ----
  reg [11:0] pushed [0:15]; integer np_ = 0; reg [2:0] pport [0:15];
  always @(posedge clk) begin
    push_ready <= push & ~push_ready;
    if (|(push & push_ready)) begin pushed[np_] <= push_data; pport[np_] <= $clog2(push & push_ready); np_ <= np_ + 1; end
  end
  reg [11:0] q [0:4]; integer qh = 0, qn = 3;
  initial begin q[0] = 12'h5A1; q[1] = 12'h3B2; q[2] = 12'hFC3; q[3] = 12'h1D4; q[4] = 12'h2E5; end
  always @(posedge clk) begin
    if (pop[2]) qh <= qh + 1;
    if (pop & ~4'b0100) begin $display("FAIL pop on wrong port %b", pop); errors = errors + 1; end
  end
  always @* begin empty[2] = (qh >= qn); pop_data[2*12 +: 12] = q[qh]; end
  integer i;
  reg [7:0] r0, r1;
  initial begin
    #50 rst_n = 1; #100;
    // WRITE: addr 0x123, L = 8, two words
    cs_lo; xfer(8'h11, rxb); xfer(8'h23, rxb); xfer(8'h07, rxb);
    for (i = 0; i < 8; i = i + 1) xfer(8'h10 + i, rxb);
    for (i = 0; i < 8; i = i + 1) xfer(8'hA0 + i, rxb);
    cs_hi;
    check("writes", nw, 2);
    check("w0 addr", wa[0], 12'h123); check("w0 data", wd[0], 64'h17161514_13121110);
    check("w1 addr", wa[1], 12'h124); check("w1 data", wd[1], 64'hA7A6A5A4_A3A2A1A0);
    // WRITE with L = 6 (rule word)
    cs_lo; xfer(8'h12, rxb); xfer(8'h00, rxb); xfer(8'h05, rxb);
    for (i = 0; i < 6; i = i + 1) xfer(8'h40 + i, rxb);
    cs_hi;
    check("w2 addr", wa[2], 12'h200); check("w2 data low 48", wd[2][47:0], 48'h4544_43424140);
    // READ: addr 0x045, L = 2, two words: data = {4{addr,4'hC}} -> bytes LSB first
    cs_lo; xfer(8'h20, rxb); xfer(8'h45, rxb); xfer(8'h01, rxb); xfer(8'h00, rxb);   // turnaround
    xfer(8'h00, r0); xfer(8'h00, r1); check("r0 word", {r1, r0}, 16'h045C);
    xfer(8'h00, r0); xfer(8'h00, r1); check("r1 word", {r1, r0}, 16'h046C);
    cs_hi;
    // PUSH: port 3, tag 9, three bytes
    cs_lo; xfer(8'h33, rxb); xfer(8'h09, rxb); xfer(8'hDE, rxb); xfer(8'hAD, rxb); xfer(8'hBE, rxb); cs_hi;
    check("pushes", np_, 3); check("push0", pushed[0], 12'h9DE); check("push2", pushed[2], 12'h9BE);
    check("push port", pport[1], 3);
    // POP: port 2, three entries + one beyond empty
    cs_lo; xfer(8'h42, rxb); xfer(8'h00, rxb);
    for (i = 0; i < 3; i = i + 1) begin
      xfer(8'h00, r0); xfer(8'h00, r1);
      check("pop hdr", r0, {1'b1, 3'b0, q[i][11:8]}); check("pop data", r1, q[i][7:0]);
    end
    xfer(8'h00, r0); xfer(8'h00, r1); check("pop empty hdr", r0[7], 1'b0);
    cs_hi;
    // POP frames that stop after the data byte, or after the turnaround byte, lose nothing; x = 10 is no port
    qn = 5;
    for (i = 3; i < 5; i = i + 1) begin
      cs_lo; xfer(8'h42, rxb); xfer(8'h00, rxb); cs_hi;
      cs_lo; xfer(8'h4A, rxb); xfer(8'h00, rxb); xfer(8'h00, r0); xfer(8'h00, r1); cs_hi; check("pop x = 10", r0[7], 1'b0);
      cs_lo; xfer(8'h42, rxb); xfer(8'h00, rxb); xfer(8'h00, r0); xfer(8'h00, r1); cs_hi;
      check("single pop hdr", r0, {1'b1, 3'b0, q[i][11:8]}); check("single pop data", r1, q[i][7:0]);
    end
    check("pops", qh, 5);
    // PUSH to a missing port sets its flag and does not block the next push; x = 9 does nothing
    cs_lo; xfer(8'h35, rxb); xfer(8'h01, rxb); xfer(8'h11, rxb); cs_hi;
    cs_lo; xfer(8'h39, rxb); xfer(8'h01, rxb); xfer(8'h22, rxb); cs_hi;
    cs_lo; xfer(8'h30, rxb); xfer(8'h07, rxb); xfer(8'h33, rxb); cs_hi;
    check("pushes after bad ports", np_, 4); check("push3", pushed[3], 12'h733); check("push3 port", pport[3], 0);
    cs_lo; xfer(8'h50, rxb); for (i = 0; i < 6; i = i + 1) xfer(8'h00, r0); cs_hi; check("overflow flags", r0, 8'h20);
    check("idle MISO, no interrupt", miso, 1'b0);
    // IRQ: mask 0x05, raise src 0 and 1 -> pending 03, irq (bit 0 masked in)
    cs_lo; xfer(8'h60, rxb); xfer(8'h05, rxb); xfer(8'h00, rxb); cs_hi;
    irq_src = 8'h03; #200; check("irq", irq, 1'b1); check("interrupt on idle MISO", miso, 1'b1);
    cs_lo; xfer(8'h50, rxb); check("first byte reads 0", rxb, 0); xfer(8'h00, rxb); xfer(8'h00, r0); xfer(8'h00, r1); cs_hi;
    check("status pend", r0, 8'h03); check("status mask", r1, 8'h05);
    cs_lo; xfer(8'h60, rxb); xfer(8'h05, rxb); xfer(8'h01, rxb); cs_hi; #200;
    check("irq cleared", irq, 1'b0);
    cs_lo; xfer(8'h50, rxb); xfer(8'h00, rxb); xfer(8'h00, r0); cs_hi; check("pend after clr", r0, 8'h02);
    // a source that rises in the clock of its own clear stays pending
    irq_src = 0; #100;
    fork
      begin cs_lo; xfer(8'h60, rxb); xfer(8'h05, rxb); xfer(8'hff, rxb); cs_hi; end
      begin @(negedge clk); while (!(dut.byte_done && dut.op == 6 && dut.nbyte == 2)) @(negedge clk); irq_src[2] = 1; end
    join
    check("set wins over clear", dut.pend, 8'h04);
    if (errors == 0) $display("PASS tb_host_spi NP=%0d SCK=%0.1f ns", NP, SCK_NS);
    else $display("FAIL tb_host_spi: %0d errors", errors);
    $finish;
  end
endmodule
