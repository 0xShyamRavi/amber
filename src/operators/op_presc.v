// shared prescaler
// For the "16-bit timer + shared 8-bit prescaler" option: tick every (D + 1) clocks.
module op_presc #(
  parameter W = 8,
  parameter LATCH = 1
) (
  input          clk, rst_n,
  input          cfg_we,
  input  [3:0]   cfg_addr,
  input  [15:0]  cfg_wdata,
  output reg     tick
);
  wire [W-1:0] D;
  op_cfg #(.CW(W), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(D));
  reg [W-1:0] c;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin c <= 0; tick <= 0; end
    else begin tick <= c == D; c <= (c == D) ? {W{1'b0}} : c + 1'b1; end
endmodule
