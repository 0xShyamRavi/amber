// R2: pair codec on a GPIO pin pair.
//
// Sits between the crossbar and the two bidir pin cells of a pair (p = 0: D+ / TD+, p = 1: D- / TD-).
// When enabled it replaces the pair's crossbar OUT/OE columns (the pins must be in bidir mode 2,
// dynamic OE); disabled, the crossbar columns pass through unchanged.
//   mode 0  off (pass-through)
// The codec uses only the pair's own crossbar slots: transmit controls come from the pair's 2 OUT and
// 2 OE columns (tx_d = OUT0, tx_se0 = OUT1, tx_en = OE0), and rx_d / rx_se0 replace the two pins'
// rows (lvl), so enabling a codec adds no crossbar rows or columns.
//   mode 1  USB (full/low speed): receive line state from the synchronised D+/D-:
//           J = D+ & ~D- (full speed; low speed swaps J/K, cfg ls), K, SE0 = ~D+ & ~D-, SE1 error;
//           rx_d = 1 on J (NRZI line data), rx_se0 level, events: se0 rise (bus reset / EOP start),
//           se0 fall (EOP end), se1 rise (one clock each). Drive from crossbar columns tx_en / tx_d / tx_se0:
//           D+ = tx_se0 ? 0 : (tx_d ^ ls), D- = tx_se0 ? 0 : ~(tx_d ^ ls), OE on both while tx_en.
//   mode 2  Ethernet 10BASE-T transmit: TD+ = tx_d, TD- = ~tx_d while tx_en, both 0 (idle) otherwise,
//           OE always on. RD is a plain input pin (squelch / receiver outside); rd_q is its
//           synchronised value passed to the crossbar and an edge event for the TIA.
// Outputs are registered (the pin cells register OUT/OE again: 2 clocks crossbar -> pad).
// Config: 3 bits {ls, mode[1:0]}, one LATCH=2 word per codec.
module pair_codec #(
  parameter LATCH = 2
) (
  input        clk, rst_n,
  input        cfg_we,
  input [15:0] cfg_wdata,
  input  [1:0] rb,           // synchronised pad values of the pair (from the pin cells)
  input        rd,           // synchronised RD input pin (Ethernet)
  input  [1:0] x_val, x_oe,  // the pair's crossbar OUT / OE columns
  output [1:0] p_val, p_oe,  // to the pin cells' o_val / o_oe
  output       active,       // mode != 0: rx_d / rx_se0 replace the pair's crossbar rows
  output       rx_d, rx_se0, // to the crossbar
  output [2:0] ev            // {se1 / rd edge, se0 fall, se0 rise}
);
  wire [2:0] c;
  op_cfg #(.CW(3), .AW(1), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(1'b0), .wdata(cfg_wdata), .q(c));
  wire [1:0] mode = c[1:0];
  wire ls = c[2];
  wire tx_d = x_val[0], tx_se0 = x_val[1], tx_en = x_oe[0];
  assign active = mode != 0;
  reg [1:0] v, oe;
  reg rxd, se0, se0_p, se1_p, rd_p;
  wire j = rb[0] & ~rb[1], k = ~rb[0] & rb[1], s0 = ~rb[0] & ~rb[1], s1 = rb[0] & rb[1];
  wire d = tx_d ^ ls;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin v <= 0; oe <= 0; rxd <= 0; se0 <= 0; se0_p <= 0; se1_p <= 0; rd_p <= 0; end
    else begin
      case (mode)
        2'd1: begin v <= tx_se0 ? 2'b00 : {~d, d}; oe <= {2{tx_en}}; end
        2'd2: begin v <= tx_en ? {~tx_d, tx_d} : 2'b00; oe <= 2'b11; end
        default: begin v <= x_val; oe <= x_oe; end
      endcase
      rxd   <= (mode == 2) ? rd : ((j & ~ls) | (k & ls));
      se0   <= (mode == 1) & s0;
      se0_p <= se0;
      se1_p <= s1;
      rd_p  <= rd;
    end
  assign p_val = v; assign p_oe = oe;
  assign rx_d = rxd; assign rx_se0 = se0;
  assign ev = {(mode == 1) ? s1 & ~se1_p : (mode == 2) & (rd ^ rd_p), ~se0 & se0_p, se0 & ~se0_p};
endmodule
