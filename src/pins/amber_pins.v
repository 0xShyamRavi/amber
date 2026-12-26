// R7: Tiny Tapeout pin map.
//
// Pin map (fixed part):
//   ui_in[0]  SCK      host SPI (fixed)          ui_in[1]  CS_N   host SPI (fixed)
//   ui_in[2]  MOSI     host SPI (fixed)          uo_out[7] MISO   host SPI (fixed, always driven)
//   rst_n, clk, ena    TT                         (ena is ignored: TT holds it high when selected)
// Through the crossbar (GPIO pin cells, R1):
//   ui_in[7:3]   5 input pins     -> crossbar rows (lvl) + TIA events (rise/fall)
//   uo_out[6:0]  7 output pins    <- crossbar columns
//   uio[7:0]     8 bidir pins     <- crossbar OUT columns + 8 dynamic-OE columns; -> rows + events
//   pair codecs (R2) on uio[1:0] (codec 0) and uio[3:2] (codec 1); RD for codec i on ui_in[3 + i].
//   An enabled codec takes its controls from the pair's OUT/OE columns and returns rx_d / rx_se0 on
//   the pair's rows: no extra crossbar rows or columns.
// uio_oe comes from the bidir pin cells (mode 0 input, 1 output, 2 crossbar OE, 3 open-drain).
// amber_pins is the pad-side layer of tt_um_0xshyamravi_amber: the GPIO bank and the pair codecs, with the
// host SPI pins passed straight through. Its ports on the core side are what the crossbar, the TIA
// event vector and the host SPI see.
module amber_pins #(
  parameter NCODEC = 2,
  parameter FILT = 1,
  parameter LATCH = 2
) (
  input                clk, rst_n,
  // TT pads
  input  [7:0]         ui_in,
  output [7:0]         uo_out,
  input  [7:0]         uio_in,
  output [7:0]         uio_out, uio_oe,
  // host SPI
  output               sck, cs_n, mosi,
  input                miso,
  input                pins_en,    // CTRL bit 9: 0 = uio are inputs, uo_out[6:0] = 0
  // config (gpio: words 0-4 and 6; codec i: 1 word)
  input                gpio_we,
  input  [NCODEC-1:0]  codec_we,
  input  [2:0]         cfg_addr,
  input  [15:0]        cfg_wdata,
  // crossbar side
  input  [14:0]        o_val,      // 7 out pins, 8 bidir pins
  input  [7:0]         o_oe,
  output [12:0]        lvl,        // 5 input pins, 8 bidir pins (a codec's rx_d / rx_se0 on its pair's rows)
  output [12:0]        rise, fall,
  output [12:0]        rb,
  output [3*NCODEC-1:0] codec_ev
);
  assign sck = ui_in[0]; assign cs_n = ui_in[1]; assign mosi = ui_in[2];
  wire [6:0] uo;
  assign uo_out = {miso, uo};
  wire [14:0] v;
  wire [7:0] oe;
  wire [2*NCODEC-1:0] pv, poe;
  wire [NCODEC-1:0] act, rxd, rxs;
  wire [12:0] glvl;
  pair_codecs #(.NP(NCODEC), .LATCH(LATCH)) u_pc (.clk(clk), .rst_n(rst_n), .cfg_we(codec_we), .cfg_wdata(cfg_wdata),
    .rb(rb[5 +: 2*NCODEC]), .rd(rb[0 +: NCODEC]), .x_val(o_val[7 +: 2*NCODEC]), .x_oe(o_oe[0 +: 2*NCODEC]),
    .p_val(pv), .p_oe(poe), .active(act), .rx_d(rxd), .rx_se0(rxs), .ev(codec_ev));
  genvar i;
  generate
    for (i = 0; i < NCODEC; i = i + 1) begin : g_rx
      assign lvl[5 + 2*i +: 2] = act[i] ? {rxs[i], rxd[i]} : glvl[5 + 2*i +: 2];
    end
  endgenerate
  assign lvl[4:0] = glvl[4:0];
  assign lvl[12:5 + 2*NCODEC] = glvl[12:5 + 2*NCODEC];
  assign v  = {o_val[14:7 + 2*NCODEC], pv, o_val[6:0]};
  assign oe = {o_oe[7:2*NCODEC], poe};
  gpio_bank #(.NI(5), .NO(7), .NB(8), .FILT(FILT), .LATCH(LATCH)) u_gpio (.clk(clk), .rst_n(rst_n),
    .cfg_we(gpio_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .en(pins_en), .ui(ui_in[7:3]), .uo(uo), .uio_in(uio_in),
    .uio_out(uio_out), .uio_oe(uio_oe), .o_val(v), .o_oe(oe), .lvl(glvl), .rise(rise), .fall(fall), .rb(rb));
endmodule
