// Action ALU: one operation on two W-bit operands.
module tia_alu #(parameter W = 8) (
  input      [3:0]   op,
  input      [W-1:0] a, b,
  output reg [W-1:0] y,
  output             wr          // op writes the destination
);
  localparam SH = $clog2(W);
  assign wr = (op >= 4'd1 && op <= 4'd8);
  always @* begin
    case (op)
      4'd1: y = b;
      4'd2: y = a + b;
      4'd3: y = a - b;
      4'd4: y = a & b;
      4'd5: y = a | b;
      4'd6: y = a ^ b;
      4'd7: y = a << b[SH-1:0];
      4'd8: y = a >> b[SH-1:0];
      default: y = a;
    endcase
  end
endmodule
