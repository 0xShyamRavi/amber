// The GPIO bank: NI input, NO output and NB bidirectional pin cells (gpio_pin) and their config words.
// Words 0-4: 4 bits per pin. Word 6: output invert of the bidirectional pins, bit k for uio[k].
module gpio_bank #(
  parameter NI = 8, NO = 8, NB = 8,
  parameter FILT = 1,
  parameter LATCH = 2
) (
  input                 clk, rst_n,
  input                 cfg_we,
  input  [2:0]          cfg_addr,
  input  [15:0]         cfg_wdata,
  input                 en,         // pins enable: 0 = no pin is driven
  input  [NI-1:0]       ui,
  output [NO-1:0]       uo,
  input  [NB-1:0]       uio_in,
  output [NB-1:0]       uio_out, uio_oe,
  input  [NO+NB-1:0]    o_val,      // crossbar columns: out pins, then bidir pins
  input  [NB-1:0]       o_oe,       // crossbar columns for dynamic OE (bidir mode 2)
  output [NI+NB-1:0]    lvl,        // crossbar rows: in pins, then bidir pins
  output [NI+NB-1:0]    rise, fall, // TIA events
  output [NI+NB-1:0]    rb          // read-back
);
  localparam NP = NI + NO + NB;
  wire [4*NP-1:0] c;
  op_cfg #(.CW(4 * NP), .AW(3), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr),
    .wdata(cfg_wdata), .q(c));
  wire [NB-1:0] inv;
  tia_store #(.W(NB), .LATCH(LATCH)) u_inv (.clk(clk), .en(cfg_we && cfg_addr == 3'd6), .d(cfg_wdata[NB-1:0]), .q(inv));
  genvar k;
  generate
    for (k = 0; k < NI; k = k + 1) begin : g_i
      wire po, poe;
      gpio_pin #(.TYPE(0), .FILT(FILT)) u (.clk(clk), .rst_n(rst_n), .cfg(c[4*k +: 4]), .pad_in(ui[k]),
        .pad_out(po), .pad_oe(poe), .o_val(1'b0), .en(1'b0), .o_inv(1'b0), .o_oe(1'b0), .lvl(lvl[k]), .rise(rise[k]), .fall(fall[k]), .rb(rb[k]));
    end
    for (k = 0; k < NO; k = k + 1) begin : g_o
      wire l, r, f, b, poe;
      gpio_pin #(.TYPE(1), .FILT(FILT)) u (.clk(clk), .rst_n(rst_n), .cfg(c[4*(NI+k) +: 4]), .pad_in(1'b0),
        .pad_out(uo[k]), .pad_oe(poe), .o_val(o_val[k]), .en(en), .o_inv(1'b0), .o_oe(1'b0), .lvl(l), .rise(r), .fall(f), .rb(b));
    end
    for (k = 0; k < NB; k = k + 1) begin : g_b
      gpio_pin #(.TYPE(2), .FILT(FILT)) u (.clk(clk), .rst_n(rst_n), .cfg(c[4*(NI+NO+k) +: 4]), .pad_in(uio_in[k]),
        .pad_out(uio_out[k]), .pad_oe(uio_oe[k]), .o_val(o_val[NO+k]), .en(en), .o_inv(inv[k]), .o_oe(o_oe[k]),
        .lvl(lvl[NI+k]), .rise(rise[NI+k]), .fall(fall[NI+k]), .rb(rb[NI+k]));
    end
  endgenerate
endmodule
