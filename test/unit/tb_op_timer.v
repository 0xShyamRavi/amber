// op_timer: every mode with worked values, both restart modes, the two tick sources, capture push.
`timescale 1ns/1ps
module tb_op_timer;
  parameter LATCH = 2;
  reg clk = 0, rst_n = 0, we = 0, tick = 0, gone = 0, en = 1, edg = 0, trig = 0;
  reg [3:0] a = 0; reg [15:0] d = 0;
  wire [2:0] so; wire [1:0] ev; wire [15:0] cap; wire push, lost; wire [11:0] ent;
  wire [2:0] so0; wire [1:0] ev0; wire [15:0] cap0;
  always #5 clk = ~clk;
  op_timer #(.CAP(1), .LATCH(LATCH)) dut (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .tick(tick),
    .sin({trig, edg}), .sout(so), .ev(ev), .cap(cap), .cap_en(en), .cap_gone(gone), .cap_push(push), .cap_entry(ent), .cap_lost(lost));
  // twin without the capture register: same outputs and events, cap stays 0
  op_timer #(.CAP(0), .LATCH(LATCH)) dut0 (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a), .cfg_wdata(d), .tick(tick),
    .sin({trig, edg}), .sout(so0), .ev(ev0), .cap(cap0), .cap_en(en), .cap_gone(gone), .cap_push(), .cap_entry(), .cap_lost());
  integer err = 0, tc = 0, nl, nt, nh, ne, i, first;
  always @(negedge clk) begin tc = tc + 1; tick = tc % 4 == 0; end                    // prescaler: every 4 clocks
  always @(negedge clk) if (rst_n && ({so, ev} !== {so0, ev0} || cap0 !== 0)) begin $display("FAIL twin"); err = err + 1; end
  task chk(input [319:0] m, input integer got, input integer want);
    if (got !== want) begin $display("FAIL %0s: got %0d want %0d", m, got, want); err = err + 1; end endtask
  task wr(input [3:0] aa, input [15:0] dd); begin @(negedge clk); a = aa; d = dd; we = 1; @(negedge clk); we = 0; @(negedge clk); end endtask
  task cfg(input [15:0] P, input [15:0] T, input [7:0] B, input [15:0] w2);
    begin wr(0, P); wr(1, T); wr(3, B); wr(2, w2); end endtask
  // count outputs over n clocks; first = clock of the first lead
  task run(input integer n); begin
    nl = 0; nt = 0; nh = 0; ne = 0; first = -1;
    for (i = 0; i < n; i = i + 1) begin @(negedge clk); if (so[0] && first < 0) first = i;
      nl = nl + so[0]; nt = nt + so[1]; nh = nh + so[2]; ne = ne + ev[1]; end end endtask
  localparam PSEL = 1 << 7, TMODE = 1 << 8, WCLK = 1 << 9, CPUSH = 1 << 10, OSH = 1 << 6, GPOL = 1 << 5, RISE = 1 << 3, BOTH = 3 << 3;
  initial begin
    repeat (3) @(negedge clk); rst_n = 1;
    cfg(16'h2000, 0, 0, 0); run(80); chk("rate leads", nl, 10); chk("rate level (acc[15])", nh, 40);
    cfg(9, 4, 0, 1); run(20); run(100); chk("clock leads", nl, 10); chk("clock trails", nt, 10); chk("clock level", nh, 40);
    cfg(9, 4, 0, 1 | PSEL); run(40); run(400); chk("prescaled leads", nl, 10); chk("prescaled level", nh, 160);
    // resync: an edge loads T, the next lead comes P + 1 - T clocks later; edges within B ticks are ignored
    cfg(19, 5, 8, 2 | BOTH); run(7); edg = 1; @(negedge clk); run(40); chk("resync lead position", first, 14); chk("resync leads", nl, 2);
    edg = 0; repeat (4) @(negedge clk); edg = 1; run(12); chk("blanked edge", first, 11);
    cfg(9, 4, 0, 3 | GPOL); edg = 0; run(50); chk("gate closed", nl, 0); edg = 1; run(100); chk("gate open", nl, 10); edg = 0;
    // pulse: one shot per trig; wclk: 8 clocks high although the period counts prescaler ticks
    cfg(20, 8, 0, 4 | OSH); run(60); chk("no shot before trig", nh + nl, 0); trig = 1; run(100); trig = 0; chk("one shot", nl, 1); chk("one shot level", nh, 7);   // a restart counts in its own clock
    cfg(20, 8, 0, 4 | PSEL | WCLK); while (so[2]) @(negedge clk); while (!so[2]) @(negedge clk);
    nh = 0; while (so[2]) begin nh = nh + 1; @(negedge clk); end nl = 0; while (!so[2]) begin nl = nl + 1; @(negedge clk); end
    chk("wclk width", nh, 8); chk("wclk rest", nl, 13 * 4);
    // hold while trig is high
    cfg(9, 4, 0, 1 | TMODE); run(15); trig = 1; run(50); chk("held", nl + nt, 0); chk("held level", nh <= 1, 1); trig = 0; run(10); chk("restarts after the hold", first, 9);
    // capture: ticks between edges, saturation, two entries, a capture in between is lost
    cfg(0, 0, 0, 5 | RISE | CPUSH); edg = 1; @(negedge clk); edg = 0; repeat (299) @(negedge clk);
    chk("first capture waits", push, 1); gone = 1; repeat (2) @(negedge clk); gone = 0; repeat (298) @(negedge clk);
    edg = 1; @(negedge clk); chk("capture", cap, 600); chk("low entry", ent, 12'h058); chk("waits", push, 1); edg = 0;
    repeat (9) @(negedge clk); edg = 1; #1 chk("lost", lost, 1); @(negedge clk); chk("kept", cap, 600); chk("event", ev[1], 1); edg = 0;
    gone = 1; @(negedge clk); gone = 0; chk("high entry", ent, 12'h102); gone = 1; @(negedge clk); gone = 0; chk("done", push, 0);
    dut.cnt = 16'hfffd; dut0.cnt = 16'hfffd; repeat (9) @(negedge clk); edg = 1; @(negedge clk); chk("saturates", cap, 16'hffff); edg = 0; gone = 1; repeat (3) @(negedge clk); gone = 0;
    en = 0; repeat (5) @(negedge clk); edg = 1; @(negedge clk); chk("gated: no push", push, 0); chk("gated: value", cap, 9); edg = 0; en = 1;
    // time-out: silent until armed, once per arming, trig restarts it too
    cfg(20, 0, 0, 6 | BOTH); run(50); chk("not armed", ne + nh, 0);
    edg = 1; run(100); chk("expires once", ne, 1); chk("level until then", nh, 20);
    edg = 0; run(15); trig = 1; run(15); chk("trig restarts", ne, 0); run(15); chk("then expires", ne, 1); trig = 0;
    // a write to word 2 stops a running shot; with tmode = 1 the end of the hold starts one
    cfg(40, 30, 0, 4 | OSH); trig = 1; run(10); chk("shot runs", nh > 8, 1); trig = 0; wr(2, 4 | OSH); run(80); chk("stopped by word 2", nh + nl, 0);
    cfg(20, 8, 0, 4 | OSH | TMODE); trig = 1; run(20); chk("no shot during the hold", nh + nl, 0); trig = 0; run(60); chk("shot after the hold", nl, 1);
    // only word 2 restarts
    cfg(99, 0, 0, 1); run(50); wr(1, 5); run(60); chk("a write to T does not restart", first, 45);
    if (err == 0) $display("PASS tb_op_timer LATCH=%0d", LATCH); else $display("FAIL tb_op_timer: %0d errors", err);
    $finish;
  end
endmodule
