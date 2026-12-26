// Round 2 operators, spec v2: 7 multi-mode types.
//
// Uniform shape: sin[] = 1-bit stream/strobe inputs from the crossbar, sout[] = 1-bit
// stream/strobe outputs to the crossbar, ev[] = events to the TIA, optional word port to the
// FIFO pool. Config: 16-bit words at cfg_addr (op_cfg), stored in latches (LATCH=1: gate
// ~clk & en; LATCH=2: gate from a registered enable; 0: flops). Writes only under halt.
// FULL = 1: all modes of the spec; FULL = 0: the minimal single-mode operator of the same
// widths (the "price of flexibility" reference).

// config words
module op_cfg #(
  parameter CW = 16,
  parameter AW = 4,
  parameter LATCH = 1
) (
  input           clk, we,
  input  [AW-1:0] addr,
  input  [15:0]   wdata,
  output [CW-1:0] q
);
  localparam NW = (CW + 15) / 16;
  wire [NW*16-1:0] all;
  genvar i;
  generate
    for (i = 0; i < NW; i = i + 1) begin : g_w
      localparam WW = (i == NW - 1) ? CW - 16 * i : 16;
      tia_store #(.W(WW), .LATCH(LATCH), .KEEP(0)) u_w (.clk(clk), .en(we && addr == i), .d(wdata[WW-1:0]),
                                               .q(all[16*i +: WW]));
      if (WW < 16) begin : g_pad
        assign all[16*i + WW +: 16 - WW] = 0;
      end
    end
  endgenerate
  assign q = all[CW-1:0];
endmodule
