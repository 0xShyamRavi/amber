// R5 v2 smoke test: OR-merge of slot strobes, push entry {slot tag, data} with lower slot winning,
// combinational cmd lines (REGCMD=0) vs registered pool / event side (REG=1), configurable event select
// (16 positions over 32 sources), event-vector assembly.
module tb_tia_fabric;
  reg clk = 0, rst_n = 0;
  reg [127:0] pop = 0, push = 0, cmd = 0; reg [31:0] pd = 0;
  reg [34:0] oe = 0; reg [31:0] gs = 0; reg me = 0; reg [11:0] emp = 12'hfff; reg [143:0] dout = 0; reg [31:0] caps = 0;
  reg cwe = 0; reg [3:0] ca = 0; reg [4:0] cd = 0;
  wire [11:0] fpush, fpop; wire [143:0] fdin; wire [31:0] c;
  wire [63:0] ev, ftag, ext; wire [15:0] fne;
  reg [11:0] gone = 12'hfff; wire [3:0] stall; wire [11:0] lost;
  reg [11:0] land = 0; reg st = 0; reg [63:0] txn = 0; wire [15:0] ftxn;
  always #5 clk = ~clk;
  tia_fabric dut (.clk(clk), .rst_n(rst_n), .t_pop(pop), .t_push(push), .t_cmd(cmd), .t_push_data(pd), .t_push_tag(16'h9615), .t_txn(txn), .f_txn(ftxn), .push_gone(gone), .stall(stall), .push_lost(lost),
    .f_push(fpush), .f_pop(fpop), .f_din(fdin), .cmd(c), .cfg_we(cwe), .cfg_addr(ca), .cfg_wdata(cd),
    .op_ev(oe), .gp_src(gs), .misc_ev(me), .f_empty(emp), .f_land(land), .ha_mode(12'h006), .start(st), .f_dout(dout), .caps(caps), .ev_in(ev), .ftag(ftag),
    .ext(ext), .fne(fne));
  integer err = 0, p;
  task chk(input c, input [127:0] m); if (!c) begin $display("FAIL %0s", m); err = err + 1; end endtask
  task wsel(input [3:0] a, input [4:0] d);   // one config write, then a free clock (LATCH=2 hold rule)
    begin @(negedge clk); cwe = 1; ca = a; cd = d; @(negedge clk); cwe = 0; @(negedge clk); end
  endtask
  initial begin
    repeat (2) @(negedge clk); rst_n = 1;
    // event select: position p picks source 31 - 2p (p < 8) or source p - 8 (p >= 8)
    for (p = 0; p < 16; p = p + 1) wsel(p, p < 8 ? 31 - 2 * p : p - 8);
    @(negedge clk);
    pop[3] = 1; pop[64 + 5] = 1; cmd[32 + 31] = 1; cmd[96] = 1;
    push[32 + 7] = 1; push[96 + 7] = 1; txn = 64'h0100_0000_0000_0004; pd = {8'hdd, 8'hcc, 8'hbb, 8'haa};
    oe = 35'h4_0000_0001; gs = 32'h8000_0002; me = 1; emp = 12'hffe; dout = {{11{12'h000}}, 12'h5a3}; caps = 32'h1234_5678;
    #1 chk(c == 32'h8000_0001, "cmd merge, combinational (same clock)");
    @(negedge clk);
    chk(fpop == 12'b0000_0010_1000, "pop merge (registered)");
    chk(fpush == 12'h080 && fdin[7*12 +: 12] == {4'h1, 8'hbb}, "push: lower slot wins, with its tag");
    chk(ftxn == 16'h0104, "txn merge (registered)");
    // gsel: position 0 <- src 31 (1), position 9 <- src 1 (1), others 0 -> ev[47 + 0], ev[47 + 9]
    chk(ev[0] && ev[34] && ev[35] && !ev[36] && ev[47] && !ev[48] && ev[56] && !ev[55] && ev[63], "event vector + select");
    chk(fne == 16'h0001 && ftag[3:0] == 4'h5 && ext[7:0] == 8'ha3 && ext[63:32] == 32'h1234_5678, "fne/ftag/ext");
    dout[7:0] = 8'h77; #1 chk(ext[7:0] == 8'h77, "head bytes are not registered");
    pop = 0; push = 0; cmd = 0; txn = 0;
    #1 chk(c == 0, "cmd clears in the same clock");
    @(negedge clk);
    chk(fpop == 0 && fpush == 0, "strobes clear after one clock");
    // reselect position 3 to source 1
    wsel(3, 1); gs = 32'h0000_0002; @(negedge clk); @(negedge clk);
    chk(ev[47 + 3] && ev[47 + 9] && !ev[47], "event reselect");
    // FIFO events: 0 and 3 are levels, 1 and 2 report head arrivals
    emp = 12'hff0; repeat (2) @(negedge clk); chk(ev[38:35] == 4'b1001, "levels, no arrival");
    land = 12'h00f; @(negedge clk); land = 0; chk(ev[38:35] == 4'b1111, "arrival");
    @(negedge clk); chk(ev[38:35] == 4'b1001, "arrival is one clock");
    emp = 12'hffb; st = 1; @(negedge clk); st = 0; chk(ev[38:35] == 4'b0100, "start reports a waiting head");
    @(negedge clk); chk(ev[38:35] == 4'b0000, "once");
    // push hold: slot 1 pushes FIFO 7, the pool does not take it for 3 clocks
    gone = 0; push = 0; push[32 + 7] = 1; pd = 32'h0000_bb00;
    #1 chk(stall == 4'b0010, "stall in the clock of the action");
    @(negedge clk); push = 0; pd = 0;
    chk(fpush == 12'h080 && stall == 4'b0010, "held, slot stalled");
    push[96 + 7] = 1; pd = 32'hdd00_0000; #1 chk(lost == 12'h080, "second entry for a held FIFO is lost");
    @(negedge clk); push = 0; pd = 0;
    chk(fpush == 12'h080 && fdin[7*12 +: 8] == 8'hbb && stall == 4'b1010, "held entry stays");
    @(negedge clk); chk(stall == 4'b0010, "the losing slot goes on");
    gone = 12'h080; @(negedge clk); chk(fpush == 0 && stall == 0, "taken: released");
    push[2] = 1; push[64 + 2] = 1; #1 chk(lost == 12'h004, "same clock: the higher slot loses");
    @(negedge clk); push = 0; @(negedge clk); gone = 12'hfff; repeat (2) @(negedge clk); chk(stall == 0, "idle");
    if (err == 0) $display("PASS tb_tia_fabric"); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
