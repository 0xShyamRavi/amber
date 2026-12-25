// Register compare: (regs[bank][lidx] & mask) OP (rhs & mask), rhs = imm or regs[bank][ridx].
// OP: 0 ==, 1 !=, 2 < (unsigned), 3 >= (unsigned). regs is SLOTS banks x 8 registers x W bits.
module tia_regcmp #(
  parameter SLOTS = 4,
  parameter W = 8,
  parameter BKW = (SLOTS > 1) ? $clog2(SLOTS) : 1
) (
  input  [SLOTS*8*W-1:0] regs,
  input  [BKW-1:0]       bank,
  input  [2:0]           lidx,
  input  [W-1:0]         mask,
  input  [1:0]           op,
  input  [W-1:0]         imm,
  input                  rhs_is_reg,
  input  [2:0]           ridx,
  output reg             r
);
  wire [W-1:0] lhs  = regs[{bank, lidx} * W +: W];
  wire [W-1:0] rreg = regs[{bank, ridx} * W +: W];
  wire [W-1:0] a = lhs & mask;
  wire [W-1:0] b = (rhs_is_reg ? rreg : imm) & mask;
  always @* begin
    case (op)
      2'd0: r = (a == b);
      2'd1: r = (a != b);
      2'd2: r = (a < b);
      default: r = (a >= b);
    endcase
  end
endmodule
