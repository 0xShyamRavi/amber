// R1: GPIO pin cell and the 24-pin bank (8 in on ui_in, 8 out on uo_out, 8 bidir
// on uio).
//
// Input side (in and bidir pins): 2-flop synchroniser, optional invert, optional glitch filter
// (FILT = 1: the filtered level follows the synchronised input only after it has been stable for
// flen + 1 samples, flen = 1..3, i.e. 2..4 samples; flen = 0 is no filter), then rise/fall event
// pulses (one clock) from the filtered level. lvl goes to the crossbar, rise/fall to the TIA event
// vector, the raw synchronised pad value to read-back.
// Output side (out and bidir pins): registered OUT. Bidir mode: 0 input, 1 push-pull output,
// 2 output with dynamic OE from the crossbar (o_oe), 3 open-drain (I2C): OUT = 0, OE = ~value.
// OUT/OE are registered (pad timing: one flop to the pad). en = 0 (pins enable, CTRL bit 9) forces both
// flops to 0 whatever the configuration says.
// Config per pin, 4 bits (LATCH=2 storage, 16-bit words, 4 pins per word):
//   in:    [1:0] flen, [2] invert
//   out:   [2] invert
//   bidir: [1:0] flen, [3:2] mode; the output invert comes in on o_inv
module gpio_pin #(
  parameter TYPE = 2,     // 0 in, 1 out, 2 bidir
  parameter FILT = 1
) (
  input        clk, rst_n,
  input  [3:0] cfg,
  input        pad_in,    // ui_in / uio_in
  output       pad_out,   // uo_out / uio_out
  output       pad_oe,    // uio_oe (bidir), 1 for out pins
  input        o_val,     // from the crossbar
  input        en,         // pins enable
  input        o_inv,      // output invert (bidir)
  input        o_oe,      // dynamic OE from the crossbar (bidir mode 2)
  output       lvl, rise, fall,
  output       rb          // synchronised raw pad value (read-back)
);
  generate
    if (TYPE != 1) begin : g_in
      reg s1, s2, f, p;
      wire sv = s2 ^ (TYPE == 0 ? cfg[2] : 1'b0);
      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin s1 <= 0; s2 <= 0; end else begin s1 <= pad_in; s2 <= s1; end
      if (FILT) begin : g_f
        reg [1:0] cnt;
        always @(posedge clk or negedge rst_n)
          if (!rst_n) begin f <= 0; cnt <= 0; end
          else if (cfg[1:0] == 0 || sv == f) begin f <= (cfg[1:0] == 0) ? sv : f; cnt <= 0; end
          else if (cnt == cfg[1:0]) begin f <= sv; cnt <= 0; end
          else cnt <= cnt + 1;
      end else begin : g_nf
        always @(posedge clk or negedge rst_n) if (!rst_n) f <= 0; else f <= sv;
      end
      always @(posedge clk or negedge rst_n) if (!rst_n) p <= 0; else p <= f;
      assign lvl = f; assign rise = f & ~p; assign fall = ~f & p; assign rb = s2;
    end else begin : g_noin
      assign lvl = 1'b0; assign rise = 1'b0; assign fall = 1'b0; assign rb = 1'b0;
    end
    if (TYPE != 0) begin : g_out
      reg q, oe;
      wire [1:0] mode = (TYPE == 1) ? 2'd1 : cfg[3:2];
      wire v = o_val ^ (TYPE == 1 ? cfg[2] : o_inv);
      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin q <= 0; oe <= 0; end
        else begin
          q  <= en & (mode != 3) & v;
          oe <= en & ((mode == 1) | ((mode == 2) & o_oe) | ((mode == 3) & ~v));
        end
      assign pad_out = q; assign pad_oe = (TYPE == 1) ? 1'b1 : oe;
    end else begin : g_noout
      assign pad_out = 1'b0; assign pad_oe = 1'b0;
    end
  endgenerate
endmodule
