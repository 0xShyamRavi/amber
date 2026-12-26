// Smoke test for tia_top (frozen Tier 1 TIA): one rule on slot 0 fires on event 3 (latched,
// consumed), executes movi r1, 0x5A with side action push target 2; the event must be consumed
// (exactly one fire). Then the same with a level-mode position (fires every cycle while high).
`timescale 1ns/1ps
module tb_tia_top;
  parameter WIN = 6, CFGL = 1, NPSV = 0, KEEPH = 0, ICG = 0;
  localparam SLOTS = 4, RW = 48, NC = 2, O_CONS = RW - 6 - 6 * NC - NC, O_ACTA = O_CONS - 20;
  reg clk = 0, rst_n = 0, start = 0, cfg_we = 0, ovf_clr = 0;
  reg [SLOTS-1:0] halt_req = 0;
  reg [11:0] cfg_addr = 0;
  reg [63:0] cfg_wdata = 0, ev_in = 0, ftag = 0, ext = 0;
  reg [15:0] fne = 0;
  wire [SLOTS-1:0] halt_ack, fire_valid, ready, setctx;
  wire [SLOTS*20-1:0] act_a;
  wire [SLOTS*8-1:0] act_b, push_data;
  wire [SLOTS*5-1:0] cur_state, ctxv;
  wire [SLOTS*32-1:0] pop, push, cmd;
  wire busy, ev_ovf;
  always #5 clk = ~clk;
  tia_top #(.WIN(WIN), .CFGL(CFGL), .NPSV(NPSV), .KEEPH(KEEPH), .ICG(ICG)) dut (.clk(clk), .rst_n(rst_n), .start(start), .halt_req(halt_req), .stall(4'd0), .halt_ack(halt_ack),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .ev_in(ev_in), .ftag(ftag),
    .fne(fne), .ext(ext), .heads(144'd0), .push_tag(), .txn(), .rewind(4'd0), .ha_mode(), .ovf_clr(ovf_clr), .act_a(act_a), .act_b(act_b), .fire_valid(fire_valid),
    .cur_state(cur_state), .ready(ready), .busy(busy), .push_data(push_data), .pop(pop),
    .push(push), .cmd(cmd), .setctx(setctx), .ctxv(ctxv), .ev_ovf(ev_ovf));
  task cfg(input integer a, input [63:0] d);
    begin @(posedge clk); #1 cfg_we = 1; cfg_addr = a; cfg_wdata = d; @(posedge clk); #1 cfg_we = 0; end
  endtask
  function [63:0] rule(input [4:0] sel0, input cons0, input [19:0] aa, input [7:0] bb);
    begin
      rule = 0; rule[RW-1] = 1; rule[RW-6 +: 5] = 0;          // valid, next state 0
      rule[RW-7 -: 6] = {sel0, 1'b0}; rule[RW-13 -: 6] = 6'd0; // cond1 = TRUE
      rule[O_CONS] = cons0; rule[O_ACTA +: 20] = aa; rule[0 +: 8] = bb;
    end
  endfunction
  integer i, n, errors = 0;
  initial begin
    repeat (2) @(posedge clk); #1 rst_n = 1;
    halt_req = 4'hf;
    for (i = 0; i < 64; i = i + 1) cfg(12'h200 + i, i % 16);     // pre-selects (slot 0 entry j = gsig j)
    for (i = 0; i < 16; i = i + 1) cfg(12'h480 + i, 0);          // tag-match units off
    cfg(12'h300 + 0, 0); cfg(12'h300 + 2, 0); cfg(12'h300 + 4, 0); cfg(12'h300 + 6, 0);
    for (i = 0; i < 4; i = i + 1) cfg(12'h380 + i, 0);
    cfg(12'h500, ~64'h20);                                        // position 5 level, rest latched
    for (i = 170; i < 256; i = i + 1) cfg(i, 0);                  // index: count 0 everywhere
    cfg(0, rule(5'd16 + 3, 1, {5'h11, 3'd1, 4'd0, 8'h5A}, {3'd2, 5'd2}));  // ev3 -> movi r1,5A; push 2
    cfg(1, rule(5'd16 + 5, 1, {5'h11, 3'd2, 4'd0, 8'hA5}, {3'd1, 5'd7}));  // lvl5 -> movi r2,A5; pop 7
    cfg(170, {4'd0, 4'd2, 8'd0});                                 // slot 0 state 0: rules 0..1
    halt_req = 0;
    @(posedge clk); #1 start = 1; @(posedge clk); #1 start = 0;
    repeat (10) @(posedge clk); #1;
    // latched event 3: one pulse -> exactly one fire, push 2 with data 0x5A
    ev_in[3] = 1; @(posedge clk); #1 ev_in[3] = 0;
    n = 0;
    for (i = 0; i < 8; i = i + 1) begin
      if (fire_valid[0]) begin
        n = n + 1;
        if (!push[2] || push_data[7:0] !== 8'h5A) begin $display("FAIL push %b data %h", push[2], push_data[7:0]); errors = errors + 1; end
      end
      @(posedge clk); #1;
    end
    if (n != 1) begin $display("FAIL latched event fired %0d times", n); errors = errors + 1; end
    // level position 5: held high 4 cycles -> fires while high, consume ignored
    ev_in[5] = 1;
    n = 0;
    for (i = 0; i < 10; i = i + 1) begin
      if (i == 4) ev_in[5] = 0;
      if (fire_valid[0] && pop[7]) n = n + 1;
      @(posedge clk); #1;
    end
    if (n != 4) begin $display("FAIL level position fired %0d times", n); errors = errors + 1; end
    // overflow: two pulses on event 3 while the slot is halted -> global overflow
    halt_req[0] = 1; repeat (2) @(posedge clk); #1;
    ev_in[3] = 1; @(posedge clk); #1 ev_in[3] = 0; @(posedge clk); #1 ev_in[3] = 1; @(posedge clk); #1 ev_in[3] = 0;
    @(posedge clk); #1;
    if (!ev_ovf) begin $display("FAIL no event overflow"); errors = errors + 1; end
    ovf_clr = 1; @(posedge clk); #1 ovf_clr = 0; @(posedge clk); #1;
    if (ev_ovf) begin $display("FAIL overflow not cleared"); errors = errors + 1; end
    if (errors == 0) $display("PASS tb_tia_top"); else $display("FAIL tb_tia_top: %0d errors", errors);
    $finish;
  end
endmodule
