// Rule SRAM wrapper: the rule (+ index) macro and an optional separate index macro, single port each.
// Rule (+ index) macro and the optional separate index macro, single port each.
//   RW=48: RM_IHPSG13_1P_256x48_c2_bm_bist (596.48 x 118.78 um, 70,850 um2)
//   RW=64: RM_IHPSG13_1P_256x64_c2_bm_bist (784.48 x 118.78 um, 93,181 um2)
//   index: RM_IHPSG13_1P_256x16_c2_bm_bist (236.80 x 118.78 um, 28,127 um2), IDX_SEP=1 only
// Synchronous read: rdata is valid the cycle after re and holds until the next access.
module tia_rule_mem #(
  parameter RW = 48,
  parameter IDX_SEP = 0
) (
  input           clk,
  input           r_re, r_we,
  input  [7:0]    r_addr,
  input  [RW-1:0] r_wdata,
  output [RW-1:0] r_rdata,
  input           i_re, i_we,
  input  [7:0]    i_addr,
  input  [15:0]   i_wdata,
  output [15:0]   i_rdata
);
  wire r_men = r_re | r_we;
  generate
    if (RW == 48) begin : g_r48
      RM_IHPSG13_1P_256x48_c2_bm_bist u_rule (
        .A_CLK(clk), .A_MEN(r_men), .A_WEN(r_we), .A_REN(r_re), .A_ADDR(r_addr),
        .A_DIN(r_wdata), .A_DLY(1'b1), .A_DOUT(r_rdata), .A_BM({48{1'b1}}),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(48'd0), .A_BIST_BM(48'd0));
    end else begin : g_r64
      RM_IHPSG13_1P_256x64_c2_bm_bist u_rule (
        .A_CLK(clk), .A_MEN(r_men), .A_WEN(r_we), .A_REN(r_re), .A_ADDR(r_addr),
        .A_DIN(r_wdata), .A_DLY(1'b1), .A_DOUT(r_rdata), .A_BM({64{1'b1}}),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(64'd0), .A_BIST_BM(64'd0));
    end
    if (IDX_SEP) begin : g_idx
      RM_IHPSG13_1P_256x16_c2_bm_bist u_idx (
        .A_CLK(clk), .A_MEN(i_re | i_we), .A_WEN(i_we), .A_REN(i_re), .A_ADDR(i_addr),
        .A_DIN(i_wdata), .A_DLY(1'b1), .A_DOUT(i_rdata), .A_BM({16{1'b1}}),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(16'd0), .A_BIST_BM(16'd0));
    end else begin : g_noidx
      assign i_rdata = 16'd0;
    end
  endgenerate
endmodule
