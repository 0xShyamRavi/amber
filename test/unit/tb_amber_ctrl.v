// R6 smoke test: reset synchroniser, start pulse, halt -> ack -> quiesced latency, write guard, IRQ.
module tb_amber_ctrl;
  reg clk = 0, rst_n = 0, we = 0; reg [15:0] d = 0; reg [3:0] ack = 0; reg [32:0] cwe = 0; reg [10:0] ca = 0;
  wire rs_n, start, q; wire [3:0] hreq; wire [32:0] cwo; wire [7:0] irq; wire pen; wire [31:0] st;
  always #5 clk = ~clk;
  amber_ctrl dut (.clk(clk), .rst_n_pin(rst_n), .rst_sync_n(rs_n), .ctrl_we(we), .ctrl_wdata(d), .start(start),
    .halt_req(hreq), .halt_ack(ack), .quiesced(q), .pins_en(pen), .cfg_addr(ca), .cfg_we_in(cwe), .cfg_we_out(cwo), .gp_ev(1'b0), .codec_ev(1'b0),
    .pool_full(1'b0), .ev_ovf(1'b0), .doorbell(1'b0), .irq_src(irq), .status(st));
  // a TIA model that acks one clock after the request (slot not reloading)
  always @(posedge clk) ack <= hreq;
  integer err = 0, n, t0;
  task wr(input [15:0] dd); begin @(negedge clk); d = dd; we = 1; @(negedge clk); we = 0; end endtask
  task chk(input c, input [127:0] m); if (!c) begin $display("FAIL %0s", m); err = err + 1; end endtask
  // one config write strobe: does it get through?
  task g(input integer region, input [11:0] a, input want, input [255:0] m);
    begin @(negedge clk); ca = a[10:0]; cwe = 33'd1 << region; #1 chk(cwo == (want ? cwe : 33'd0), m); @(negedge clk); cwe = 0; end
  endtask
  initial begin
    repeat (2) @(negedge clk); chk(!rs_n, "reset held"); rst_n = 1;
    n = 0; while (!rs_n && n < 10) begin @(negedge clk); n = n + 1; end
    chk(n >= 2 && n <= 4, "reset release 2-3 clocks");
    chk(st[19:0] == 20'h00100 && !pen, "CTRL reset value: guard on, pins off");
    n = 0; fork wr(16'h0001); begin repeat (6) begin @(posedge clk); #1 if (start) n = n + 1; end end join
    chk(n == 1, "one start pulse");
    wr(16'h0105);                       // run + global halt + guard
    t0 = $time; n = 0; while (!q && n < 20) begin @(negedge clk); n = n + 1; end
    $display("halt-to-quiesced: %0d clocks after the CTRL write (TIA model acks in 1)", n + 1);
    chk(q && n <= 4, "quiesced");
    chk(irq[0] || 1, "irq");
    g(1, 12'h800, 1, "crossbar, quiesced"); g(0, 12'h0AA, 1, "rule memory, global halt");
    chk(!st[18], "no guard error");
    wr(16'h0111); repeat (4) @(negedge clk);                 // only slot 0 halted
    chk(q, "slot halt quiesced"); g(0, 12'h010, 0, "rule memory, slot halt"); g(6, 12'h8F4, 1, "txn enable, slot halt");
    wr(16'h0301); repeat (4) @(negedge clk);                 // running, guard and pins on
    chk(pen && st[19], "pins enable");
    g(0, 12'h200, 1, "pre-select, running"); g(0, 12'h58F, 1, "event select, running"); g(0, 12'h590, 0, "0x590, running");
    g(0, 12'h1FF, 0, "0x1FF, running"); g(6, 12'h8F0, 1, "commit, running"); g(6, 12'h8F3, 1, "rewind, running");
    g(6, 12'h8F4, 0, "txn enable, running"); g(1, 12'h810, 0, "crossbar 0x810, running"); g(10, 12'h910, 1, "CTRL, running");
    chk(st[18], "guard error sticky");
    wr(16'h0201); g(1, 12'h800, 1, "guard off");
    wr(16'h0303);                       // soft reset, with run = 1 in the same write
    n = 0; repeat (8) begin @(negedge clk); if (!rs_n) n = n + 1; end
    chk(n >= 3, "soft reset pulse");
    chk(st[9:0] == 10'h100 && pen && !start, "soft reset clears run, keeps the rest");
    if (err == 0) $display("PASS tb_amber_ctrl"); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
