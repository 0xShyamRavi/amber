// Holding register between an operator that produces a one-clock entry and the FIFO pool.
// in_v presents d for one clock; from the next clock the entry is held on push / q until `gone` (stored,
// dropped because the FIFO is full, or discarded). An entry that arrives while the previous one stays is
// lost and reported on `lost` for one clock.
module push_hold #(parameter W = 12) (
  input              clk, rst_n,
  input              in_v,
  input  [W-1:0]     d,
  input              gone,
  output reg         push,
  output reg [W-1:0] q,
  output             lost
);
  assign lost = in_v && push && !gone;
  always @(posedge clk or negedge rst_n)
    if (!rst_n)      push <= 1'b0;
    else if (in_v)   push <= 1'b1;
    else if (gone)   push <= 1'b0;
  always @(posedge clk) if (in_v && !lost) q <= d;
endmodule
