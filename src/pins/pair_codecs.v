// NP codecs on fixed pairs of the bidir bank (codec i on uio[2i+1:2i]).
module pair_codecs #(
  parameter NP = 1, LATCH = 2
) (
  input             clk, rst_n,
  input  [NP-1:0]   cfg_we,
  input  [15:0]     cfg_wdata,
  input  [2*NP-1:0] rb,
  input  [NP-1:0]   rd,
  input  [2*NP-1:0] x_val, x_oe,
  output [2*NP-1:0] p_val, p_oe,
  output [NP-1:0]   active, rx_d, rx_se0,
  output [3*NP-1:0] ev
);
  genvar i;
  generate
    for (i = 0; i < NP; i = i + 1) begin : g_c
      pair_codec #(.LATCH(LATCH)) u (.clk(clk), .rst_n(rst_n), .cfg_we(cfg_we[i]), .cfg_wdata(cfg_wdata),
        .rb(rb[2*i +: 2]), .rd(rd[i]), .x_val(x_val[2*i +: 2]), .x_oe(x_oe[2*i +: 2]),
        .p_val(p_val[2*i +: 2]), .p_oe(p_oe[2*i +: 2]), .active(active[i]),
        .rx_d(rx_d[i]), .rx_se0(rx_se0[i]), .ev(ev[3*i +: 3]));
    end
  endgenerate
endmodule
