// M5 linear unit
// cfg: poly[W] init[W] res[W] lm1[4:0] mode[1:0] xout
// Galois register of length L (L = lm1 + 1 <= W), MSB-first: per strobe (sin1) r <= (r << 1) ^
// (fb ? poly : 0), fb = din ^ r[L-1]. sin2 rising: r <= init (frame start). Event: (r == res)
// over L bits, evaluated after each strobe (CRC residue check). mode 0 CRC; 1 shift-out (dout =
// r[L-1] ^ xout, zeros shifted in: send the CRC); 2 free-running LFSR (fb = r[L-1], din ignored,
// every clock when sin1 is tied high). FULL = 0: CRC mode only (no shift-out, no LFSR, no xout).
module op_lin #(
  parameter W = 32,
  parameter FULL = 1,
  parameter LATCH = 1,
  parameter OREG = 0            // 1: register sout
) (
  input           clk, rst_n,
  input           cfg_we,
  input  [3:0]    cfg_addr,
  input  [15:0]   cfg_wdata,
  input  [2:0]    sin,          // {init, strobe, din}
  output [0:0]    sout,
  output          ev
);
  localparam LW = $clog2(W);
  localparam CW = 3 * W + LW + 3;
  wire [CW-1:0] c;
  op_cfg #(.CW(CW), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [W-1:0] poly = c[0 +: W], init = c[W +: W], res = c[2*W +: W];
  wire [LW-1:0] lm1 = c[3*W +: LW];
  wire [1:0] mode = FULL ? c[3*W + LW +: 2] : 2'd0;
  wire xout = FULL ? c[3*W + LW + 2] : 1'b0;
  wire [W-1:0] mask = {W{1'b1}} >> (W - 1 - lm1);
  reg [W-1:0] r;
  reg iq, evq;
  wire top = r[lm1];
  wire fb = (mode == 2) ? top : (mode == 1) ? 1'b0 : (sin[0] ^ top);
  wire [W-1:0] rn = ((r << 1) ^ (fb ? poly : {W{1'b0}})) & mask;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin r <= 0; iq <= 0; evq <= 0; end
    else begin
      iq <= sin[2]; evq <= 0;
      if (sin[2] & ~iq) r <= init & mask;
      else if (sin[1]) begin r <= rn; evq <= (rn == (res & mask)); end
    end
  generate
    if (OREG) begin : g_or
      reg so_q;
      always @(posedge clk or negedge rst_n) if (!rst_n) so_q <= 0; else so_q <= top ^ xout;
      assign sout = so_q;
    end else begin : g_oc
      assign sout = top ^ xout;
    end
  endgenerate
  assign ev = evq;
endmodule
