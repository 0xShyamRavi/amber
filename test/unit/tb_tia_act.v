// A4 self-check for tia_act (PART 0): ALU ops in register / immediate / external forms on two
// slots, flag set/clear, side-action strobes, setctx. Reference model in the testbench.
`timescale 1ns/1ps
module tb_tia_act;
  parameter SLOTS = 4;
  parameter W = 16;
  reg clk = 0, rst_n = 0;
  reg [SLOTS-1:0] fire = 0;
  reg [SLOTS*20-1:0] act_a = 0;
  reg [SLOTS*8-1:0] act_b = 0;
  reg [8*W-1:0] ext = 0;
  wire [SLOTS*8*W-1:0] regs;
  wire [SLOTS*8-1:0] flags;
  wire [SLOTS*W-1:0] push_data;
  wire [SLOTS*32-1:0] pop, push, cmd, evclr;
  wire [SLOTS-1:0] setctx;
  wire [SLOTS*5-1:0] ctxv;
  always #5 clk = ~clk;
  tia_act #(.SLOTS(SLOTS), .W(W), .PART(0)) dut (.clk(clk), .rst_n(rst_n), .fire(fire),
    .act_a(act_a), .act_b(act_b), .ext(ext), .regs(regs), .flags(flags), .push_data(push_data),
    .pop(pop), .push(push), .cmd(cmd), .evclr(evclr), .setctx(setctx), .ctxv(ctxv));

  reg [W-1:0] m [0:SLOTS-1][0:7];
  integer errors = 0, s, r, t;
  reg chk = 0;
  function [19:0] A(input [4:0] op, input [2:0] dst, input [3:0] src, input [7:0] imm);
    A = {op, dst, src, imm};
  endfunction
  // one action on slot s, then compare every register of every slot with the model
  task act(input integer sl, input [19:0] a, input [7:0] b);
    reg [W-1:0] x, y; reg [3:0] op; integer sh, i, k;
    begin
      @(negedge clk);
      fire = 0; fire[sl] = 1; act_a[sl*20 +: 20] = a; act_b[sl*8 +: 8] = b;
      op = a[18:15];
      x = m[sl][a[14:12]];
      y = a[19] ? a[7:0] : (a[11] ? ext[a[10:8]*W +: W] : m[sl][a[10:8]]);
      sh = y % W;
      case (op)
        1: m[sl][a[14:12]] = y;           2: m[sl][a[14:12]] = x + y;
        3: m[sl][a[14:12]] = x - y;       4: m[sl][a[14:12]] = x & y;
        5: m[sl][a[14:12]] = x | y;       6: m[sl][a[14:12]] = x ^ y;
        7: m[sl][a[14:12]] = x << sh;     8: m[sl][a[14:12]] = x >> sh;
        default: ;
      endcase
      #1;
      if (b[7:5] == 2 && push[sl*32 + b[4:0]] !== 1'b1) begin $display("FAIL push strobe"); errors = errors + 1; end
      if (b[7:5] == 1 && pop[sl*32 + b[4:0]] !== 1'b1) begin $display("FAIL pop strobe"); errors = errors + 1; end
      if (b[7:5] == 7 && (setctx[sl] !== 1'b1 || ctxv[sl*5 +: 5] !== b[4:0])) begin $display("FAIL setctx"); errors = errors + 1; end
      if (b[7:5] == 2 && op >= 1 && op <= 8 && push_data[sl*W +: W] !== m[sl][a[14:12]]) begin
        $display("FAIL push data %h want %h", push_data[sl*W +: W], m[sl][a[14:12]]); errors = errors + 1; end
      @(posedge clk); #1 fire = 0;
      if (chk) for (i = 0; i < SLOTS; i = i + 1) for (k = 0; k < 8; k = k + 1)
        if (regs[(i*8 + k)*W +: W] !== m[i][k]) begin
          $display("FAIL slot %0d r%0d = %h want %h (action %h)", i, k, regs[(i*8 + k)*W +: W], m[i][k], a);
          errors = errors + 1;
        end
    end
  endtask
  initial begin
    repeat (2) @(posedge clk); #1 rst_n = 1;
    for (s = 0; s < SLOTS; s = s + 1) for (r = 0; r < 8; r = r + 1) begin
      m[s][r] = 0;
    end
    for (s = 0; s < SLOTS; s = s + 1) for (r = 0; r < 8; r = r + 1)
      act(s, A(5'h11, r, 0, 0), 0);                      // movi rX, 0 (registers have no reset)
    chk = 1;
    for (r = 0; r < 8; r = r + 1) ext[r*W +: W] = $urandom;
    for (t = 0; t < 300; t = t + 1)
      act($urandom % SLOTS, A({1'($urandom % 2), 4'($urandom % 10)}, $urandom % 8, $urandom % 16, $urandom % 256),
          {3'($urandom % 8 == 0 ? 2 : ($urandom % 8 == 1 ? 1 : 0)), 5'($urandom % 32)});
    // flags
    act(1, 0, {3'd4, 5'd3}); act(1, 0, {3'd4, 5'd6});
    if (flags[1*8 +: 8] !== 8'b0100_1000) begin $display("FAIL flags %b", flags[15:8]); errors = errors + 1; end
    act(1, 0, {3'd5, 5'd3});
    if (flags[1*8 +: 8] !== 8'b0100_0000) begin $display("FAIL flag clear %b", flags[15:8]); errors = errors + 1; end
    act(2, 0, {3'd7, 5'd19});
    if (errors == 0) $display("PASS tb_tia_act SLOTS=%0d W=%0d", SLOTS, W);
    else $display("FAIL tb_tia_act: %0d errors", errors);
    $finish;
  end
endmodule
