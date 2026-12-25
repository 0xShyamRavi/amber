// M7 pattern matcher
// cfg: pat[W] mask[W] tag[3:0] chain
// Shift register of the stream (per strobe sin1); match = ((sr ^ pat) & mask) == 0. With chain,
// the input is the previous unit's oldest bit (chain_bit_in) and the match also needs the previous
// unit's match (chain_match_in): two units match 64 bits. Event pulses when the match rises;
// the level and the 4-bit tag go out (the tag to the FIFO tag port). CHAIN = 0: no chain logic.
module op_pm #(
  parameter W = 32,
  parameter CHAIN = 1,
  parameter LATCH = 1
) (
  input           clk, rst_n,
  input           cfg_we,
  input  [3:0]    cfg_addr,
  input  [15:0]   cfg_wdata,
  input  [1:0]    sin,          // {strobe, din}
  output [0:0]    sout,         // match level
  output          ev,
  output [3:0]    tag,
  input           chain_bit_in, chain_match_in,
  output          chain_bit_out, chain_match_out
);
  localparam CW = 2 * W + 5;
  wire [CW-1:0] c;
  op_cfg #(.CW(CW), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [W-1:0] pat = c[0 +: W], msk = c[W +: W];
  wire ch = CHAIN ? c[2*W + 4] : 1'b0;
  reg [W-1:0] sr;
  reg mq, evq;
  wire bin = ch ? chain_bit_in : sin[0];
  wire m = (((sr ^ pat) & msk) == 0) && (!ch || chain_match_in);
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin sr <= 0; mq <= 0; evq <= 0; end
    else begin
      if (sin[1]) sr <= {sr[W-2:0], bin};
      mq <= m; evq <= m & ~mq;
    end
  assign sout = mq;
  assign ev = evq;
  assign tag = c[2*W +: 4];
  assign chain_bit_out = sr[W-1];
  assign chain_match_out = m;
endmodule
