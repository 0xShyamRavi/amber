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
  reg [143:0] heads = 0; wire [SLOTS*4-1:0] ptag; wire [SLOTS*16-1:0] txn;
  always #5 clk = ~clk;
  tia_act #(.SLOTS(SLOTS), .W(W), .NF(12)) dut (.clk(clk), .rst_n(rst_n), .fire(fire),
    .act_a(act_a), .act_b(act_b), .ext(ext), .heads(heads), .push_tag(ptag), .txn(txn), .regs(regs), .flags(flags), .push_data(push_data),
    .pop(pop), .push(push), .cmd(cmd), .evclr(evclr), .setctx(setctx), .ctxv(ctxv));

  reg [W-1:0] m [0:SLOTS-1][0:7];
  integer errors = 0, s, r, t;
  reg chk = 0;
  function [19:0] A(input [4:0] op, input [2:0] dst, input [3:0] src, input [7:0] imm);
    A = {op, dst, src, imm};
  endfunction
  // one action on slot s, then compare every register of every slot with the model
  task act(input integer sl, input [19:0] a, input [7:0] b);
    reg [W-1:0] x, y, pdw; reg [3:0] op, tgw; reg [31:0] pw, uw, cw; reg [15:0] tw; reg [11:0] h; integer sh, i, k;
    begin
      @(negedge clk);
      fire = 0; fire[sl] = 1; act_a[sl*20 +: 20] = a; act_b[sl*8 +: 8] = b;
      op = a[18:15];
      x = m[sl][a[14:12]];
      y = a[19] ? a[7:0] : (a[11] ? ext[a[10:8]*W +: W] : m[sl][a[10:8]]);
      sh = y % W;
      h = heads[(op == 9 ? a[3:0] : a[11:8])*12 +: 12];
      case (op)
        1: m[sl][a[14:12]] = y;           2: m[sl][a[14:12]] = x + y;
        3: m[sl][a[14:12]] = x - y;       4: m[sl][a[14:12]] = x & y;
        5: m[sl][a[14:12]] = x | y;       6: m[sl][a[14:12]] = x ^ y;
        7: m[sl][a[14:12]] = x << sh;     8: m[sl][a[14:12]] = x >> sh;
        9: m[sl][a[14:12]] = h[7:0];
        default: ;
      endcase
      // expected strobes and push entry
      pw = 0; uw = 0; cw = 0; tw = 0; tgw = sl;
      pdw = m[sl][a[14:12]];
      case (op)
        9:  pw[a[3:0]] = 1;
        10: if (a[19]) begin uw[a[11:8]] = 1; tgw = a[14:12]; pdw = a[7:0]; end
            else begin uw[a[3:0]] = 1; tgw = a[7:4]; pdw = y; end
        11: begin pw[a[11:8]] = 1; uw[a[3:0]] = 1; tgw = a[12] ? h[11:8] : a[7:4]; pdw = h[7:0]; end
        12: tw[4*a[13:12] + a[1:0]] = 1;
        13: cw[a[4:0]] = 1;
        14: cw[a[4] ? a[3:0] : 15 + a[3:0]] = 1;
        default: ;
      endcase
      if (b[7:5] == 1) pw[b[4:0]] = 1;
      if (b[7:5] == 2) uw[b[4:0]] = 1;
      if (b[7:5] == 3) cw[b[4:0]] = 1;
      #1;
      if (pop[sl*32 +: 32] !== pw || push[sl*32 +: 32] !== uw || cmd[sl*32 +: 32] !== cw || txn[sl*16 +: 16] !== tw) begin
        $display("FAIL strobes a %h b %h: pop %h %h push %h %h cmd %h %h txn %h %h", a, b, pop[sl*32 +: 32], pw,
          push[sl*32 +: 32], uw, cmd[sl*32 +: 32], cw, txn[sl*16 +: 16], tw); errors = errors + 1; end
      if (uw != 0 && (push_data[sl*W +: W] !== pdw || ptag[sl*4 +: 4] !== tgw)) begin
        $display("FAIL push entry a %h b %h: %h %h want %h %h", a, b, ptag[sl*4 +: 4], push_data[sl*W +: W], tgw, pdw); errors = errors + 1; end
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
    for (t = 0; t < 4000; t = t + 1) begin : rnd
      reg [19:0] a; reg [7:0] b;
      heads = {$urandom, $urandom, $urandom, $urandom, $urandom};
      a = $urandom; b = $urandom;
      if (a[18:15] == 9 || a[18:15] == 10 && !a[19] || a[18:15] == 11) a[3:0] = $urandom % 12;   // legal FIFOs
      if (a[18:15] == 10 && a[19] || a[18:15] == 11) a[11:8] = $urandom % 12;
      if (a[18:15] == 12) a[3:2] = 0;
      if (a[18:15] == 14 && a[3:0] == 15) a[3:0] = 0;
      if (b[7:5] == 2 && (a[18:15] == 10 || a[18:15] == 11)) b = 0;                              // one push path
      if (b[7:5] == 4 || b[7:5] == 5) b = 0;                                                      // flags: below
      act($urandom % SLOTS, a, b);
    end
    // check values of design input 01, section 4
    if (A(9, 3, 0, 8) != 20'h4b008 || A(10, 0, 3, 8'h59) != 20'h50359 || A(26, 3, 9, 8'hd2) != 20'hd39d2) begin
      $display("FAIL encoding"); errors = errors + 1; end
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
