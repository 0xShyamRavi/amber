// A4 (round 2): action execution for the TIA.
//
// Inputs come from the rule engine's registered winner outputs (one action per slot per cycle):
//   act_a = op[4:0] | dst[2:0] | src[3:0] | imm[7:0]   (bits 19:15 | 14:12 | 11:8 | 7:0), D-RULE
//   act_b = op[2:0] | target[4:0]                        (L48 side action B)
//
// Action A, engineer's encoding (op[4] = immediate form: operand b = zero-extended imm):
//   op[3:0]: 0 nop, 1 mov (dst = b), 2 add, 3 sub, 4 and, 5 or, 6 xor,
//            7 shl (dst << b[log2 W-1:0]), 8 shr; 9-15 nop.
//   Register form: b = src[3] ? ext[src[2:0]] (8 external W-bit sources: FIFO heads, timer
//   captures, ...) : reg[src[2:0]]. ALU result written to reg[dst]; a = reg[dst].
// Action B: op 0 none, 1 pop, 2 push, 3 cmd, 4 set-flag, 5 clear-flag, 6 event-clear, 7 setctx.
//   pop/push/cmd/event-clear: one-hot strobe on target (32 targets, per slot);
//   set/clear-flag: the slot's 8-bit flag register, bit target[2:0];
//   setctx: strobe + target as the new context value.
//   push data = the slot's ALU result of this cycle (store-and-push in one rule).
//
// Modules: tia_rf (banked registers, SLOTS x 8 x W flops, 1 write port + 2 read ports per
// slot, every register visible on `regs` for the compare units / ==0 flags), tia_alu (one
// ALU), tia_adec (action decode for one slot), tia_act (all of it, per-slot ALU).
// PART selects what tia_act contains: 0 full, 1 register file only, 2 one ALU only,
// 3 decode only (one slot).

module tia_rf #(parameter SLOTS = 4, parameter W = 8) (
  input                      clk,
  input  [SLOTS-1:0]         we,
  input  [SLOTS*3-1:0]       waddr,
  input  [SLOTS*W-1:0]       wdata,
  input  [SLOTS*3-1:0]       ra, rb,
  output [SLOTS*W-1:0]       qa, qb,
  output [SLOTS*8*W-1:0]     regs
);
  genvar s, r;
  generate
    for (s = 0; s < SLOTS; s = s + 1) begin : g_s
      wire [8*W-1:0] bank;
      for (r = 0; r < 8; r = r + 1) begin : g_r
        reg [W-1:0] q;
        always @(posedge clk) if (we[s] && waddr[s*3 +: 3] == r) q <= wdata[s*W +: W];
        assign bank[r*W +: W] = q;
      end
      assign regs[s*8*W +: 8*W] = bank;
      assign qa[s*W +: W] = bank[ra[s*3 +: 3]*W +: W];
      assign qb[s*W +: W] = bank[rb[s*3 +: 3]*W +: W];
    end
  endgenerate
endmodule
