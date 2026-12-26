// The table FSM, and three matchers chained as in the chip top.
module small_top (
  input         clk, rst_n,
  input  [4:0]  we,                 // M0, M1, M2, FSM geometry, FSM table
  input  [5:0]  addr,
  input  [15:0] wdata,
  input  [3:0]  f_in,               // {dwell, code}
  input  [2:0]  m_din, m_stb,
  output [4:0]  f_o,                // {ev0, out}
  output [2:0]  match, m_ev
);
  op_tfsm #(.OW(4), .NDS(2), .FULL(1), .LATCH(2)) f (.clk(clk), .rst_n(rst_n), .cfg_we(we[3]), .cfg_addr(addr[1:0]),
    .cfg_wdata(wdata), .tbl_we(we[4]), .tbl_addr(addr), .tbl_wdata(wdata), .sin(f_in), .sout(f_o[3:0]), .ev(f_o[4]));
  wire [2:0] cb, cm;
  genvar k;
  generate for (k = 0; k < 3; k = k + 1) begin : g_m
    op_pm #(.W(32), .CHAIN(1), .LATCH(2)) u (.clk(clk), .rst_n(rst_n), .cfg_we(we[k]), .cfg_addr(addr[3:0]), .cfg_wdata(wdata),
      .sin({m_stb[k], m_din[k]}), .sout(match[k]), .ev(m_ev[k]), .tag(),
      .chain_bit_in(k == 0 ? 1'b0 : cb[(k == 0) ? 0 : k - 1]), .chain_match_in(k == 0 ? 1'b0 : cm[(k == 0) ? 0 : k - 1]),
      .chain_bit_out(cb[k]), .chain_match_out(cm[k]));
  end endgenerate
`ifdef DUMP
  initial begin $dumpfile(`DUMP); $dumpvars(0, small_top); end
`endif
endmodule
