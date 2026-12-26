// One SerDes, as S0 in the chip top.
module serdes_top (
  input         clk, rst_n, we,
  input  [3:0]  addr,
  input  [15:0] wdata,
  input  [2:0]  in,                 // {ctl, tick, din}
  input  [11:0] tx_word,
  input         tx_valid, rx_en, rx_gone,
  output [8:0]  o,                  // {rx_lost, rx_push, tx_take, ev1, ev0, active, bstb, dout}
  output [11:0] rx_entry
);
  assign o[8] = 1'b0;
  op_serdes #(.LATCH(2)) s (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(addr), .cfg_wdata(wdata), .sin(in),
    .sout(o[2:0]), .ev(o[4:3]), .tx_word(tx_word), .tx_valid(tx_valid), .tx_take(o[5]), .rx_en(rx_en),
    .rx_gone(rx_gone), .rx_push(o[6]), .rx_entry(rx_entry), .rx_lost(o[7]));
`ifdef DUMP
  initial begin $dumpfile(`DUMP); $dumpvars(0, serdes_top); end
`endif
endmodule
