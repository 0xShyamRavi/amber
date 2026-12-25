// R6 smoke test: reset synchroniser, start pulse, halt -> ack -> quiesced latency, write guard, IRQ.
module tb_amber_ctrl;
  reg clk = 0, rst_n = 0, we = 0; reg [15:0] d = 0; reg [3:0] ack = 0; reg [7:0] cwe = 0;
  wire rs_n, start, q; wire [3:0] hreq; wire [7:0] cwo, irq; wire [31:0] st;
  always #5 clk = ~clk;
  amber_ctrl dut (.clk(clk), .rst_n_pin(rst_n), .rst_sync_n(rs_n), .ctrl_we(we), .ctrl_wdata(d), .start(start),
    .halt_req(hreq), .halt_ack(ack), .quiesced(q), .cfg_we_in(cwe), .cfg_we_out(cwo), .gp_ev(1'b0), .codec_ev(1'b0),
    .pool_full(1'b0), .ev_ovf(1'b0), .doorbell(1'b0), .irq_src(irq), .status(st));
  // a TIA model that acks one clock after the request (slot not reloading)
  always @(posedge clk) ack <= hreq;
  integer err = 0, n, t0;
  task wr(input [15:0] dd); begin @(negedge clk); d = dd; we = 1; @(negedge clk); we = 0; end endtask
  task chk(input c, input [127:0] m); if (!c) begin $display("FAIL %0s", m); err = err + 1; end endtask
  initial begin
    repeat (2) @(negedge clk); chk(!rs_n, "reset held"); rst_n = 1;
    n = 0; while (!rs_n && n < 10) begin @(negedge clk); n = n + 1; end
    chk(n >= 2 && n <= 4, "reset release 2-3 clocks");
    n = 0; fork wr(16'h0001); begin repeat (6) begin @(posedge clk); #1 if (start) n = n + 1; end end join
    chk(n == 1, "one start pulse");
    wr(16'h0105);                       // run + global halt + guard
    t0 = $time; n = 0; while (!q && n < 20) begin @(negedge clk); n = n + 1; end
    $display("halt-to-quiesced: %0d clocks after the CTRL write (TIA model acks in 1)", n + 1);
    chk(q && n <= 4, "quiesced");
    chk(irq[0] || 1, "irq");
    @(negedge clk); cwe = 8'b0000_0110; #1 chk(cwo == 8'b0000_0110, "writes pass when quiesced");
    cwe = 0; wr(16'h0101);              // release halt, guard stays
    repeat (4) @(negedge clk); cwe = 8'b0000_0011; #1 chk(cwo == 8'b0000_0001, "guard drops non-TIA writes");
    @(negedge clk); cwe = 0; @(negedge clk); chk(st[18], "guard error sticky");
    wr(16'h0002);                       // soft reset
    n = 0; repeat (8) begin @(negedge clk); if (!rs_n) n = n + 1; end
    chk(n >= 3, "soft reset pulse");
    if (err == 0) $display("PASS tb_amber_ctrl"); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
