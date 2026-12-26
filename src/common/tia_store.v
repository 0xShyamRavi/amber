// One configuration/window word in flops (LATCH=0) or latches (LATCH=1).
// Latch: transparent while clk is low and en is high (en must come from flops or settle while
// clk is high), so data is captured at the rising edge that ends the write cycle, the same
// edge a flop would use. Writes are only allowed while the reading logic is stalled
// (D-QUIESCE), so paths launched from these latches are declared false in STA.
module tia_store #(
  parameter W = 8,
  parameter LATCH = 0,
  parameter KEEP = 1             // 1: keep every bit and its net name m (src/pnr/amber.sdc finds the TIA's settings
                                 //    by it); 0: synthesis may drop bits that nothing reads
) (
  input              clk,
  input              en,
  input      [W-1:0] d,
  output     [W-1:0] q
);
  (* keep = KEEP *) reg [W-1:0] m;
  assign q = m;
  generate
    if (LATCH == 0) begin : g_ff
      always @(posedge clk) if (en) m <= d;
    end else if (LATCH == 1) begin : g_lat
      wire g = ~clk & en;
      /* verilator lint_off LATCH */  // intentional latch
      always @* if (g) m = d;
      /* verilator lint_on LATCH */
    end else begin : g_latr
      // LATCH = 2: gate from a registered enable (not a clock net); wdata must hold for the
      // clock after the write strobe
      reg e;
      always @(posedge clk) e <= en;
      /* verilator lint_off LATCH */  // intentional latch
      always @* if (e) m = d;
      /* verilator lint_on LATCH */
    end
  endgenerate
endmodule
