// local link muxes (T2b cluster)
// NM muxes of NS sources each (local operator outputs + per-cluster spill crossbar columns),
// select bits in op_cfg words. src[k*NS +: NS] are mux k's sources.
module op_lmux #(
  parameter NM = 35,
  parameter NS = 4,
  parameter LATCH = 1
) (
  input              clk,
  input              cfg_we,
  input  [3:0]       cfg_addr,
  input  [15:0]      cfg_wdata,
  input  [NM*NS-1:0] src,
  output [NM-1:0]    y
);
  localparam SB = $clog2(NS);
  wire [NM*SB-1:0] c;
  op_cfg #(.CW(NM * SB), .AW(4), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  genvar k;
  generate
    for (k = 0; k < NM; k = k + 1) begin : g_m
      wire [NS-1:0] s = src[k*NS +: NS];
      assign y[k] = s[c[k*SB +: SB]];
    end
  endgenerate
endmodule
