// R1 smoke test: synchroniser + glitch filter lengths, rise/fall, invert, out/bidir modes, open drain.
module tb_gpio;
  parameter FILT = 1;
  reg en = 0; reg clk = 0, rst_n = 0, we = 0; reg [2:0] a = 0; reg [15:0] d = 0;
  reg [4:0] ui = 0; reg [7:0] uio_in = 0; reg [14:0] o_val = 0; reg [7:0] o_oe = 0;
  wire [6:0] uo; wire [7:0] uio_out, uio_oe; wire [12:0] lvl, rise, fall, rb;
  always #5 clk = ~clk;
  gpio_bank #(.NI(5), .NO(7), .NB(8), .FILT(FILT), .LATCH(2)) dut (.clk(clk), .rst_n(rst_n), .cfg_we(we), .cfg_addr(a),
    .cfg_wdata(d), .en(en), .ui(ui), .uo(uo), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe), .o_val(o_val), .o_oe(o_oe),
    .lvl(lvl), .rise(rise), .fall(fall), .rb(rb));
  integer err = 0, nr, nf, i;
  task wr(input [2:0] aa, input [15:0] dd); begin @(negedge clk); a = aa; d = dd; we = 1; @(negedge clk); we = 0; repeat (2) @(negedge clk); end endtask
  // pins: ui 0-4 (cfg nibbles 0-4), uo 5-11, uio 12-19 -> words: w0 = pins 0-3, w1 = 4-7, w2 = 8-11, w3 = 12-15, w4 = 16-19
  initial begin
    repeat (3) @(negedge clk); rst_n = 1;
    for (i = 0; i < 5; i = i + 1) wr(i, 16'h0000);   // every config word is written (latches start unknown)
    // ui0: no filter; ui1: flen 3 (4 samples); ui2: invert
    wr(0, 16'h0430);
    // glitch of 2 clocks on ui0 and ui1: ui0 sees it, ui1 must not
    nr = 0; nf = 0;
    fork
      begin @(negedge clk); ui[1:0] = 2'b11; repeat (2) @(negedge clk); ui[1:0] = 0; end
      begin repeat (12) begin @(posedge clk); #1 if (rise[1]) nr = nr + 1; if (rise[0]) nf = nf + 1; end end
    join
    if (FILT && nr != 0) begin $display("FAIL filter passed a 2-clock glitch"); err = err + 1; end
    if (nf != 1) begin $display("FAIL unfiltered pin missed the glitch (%0d)", nf); err = err + 1; end
    // long pulse on ui1: exactly one rise and one fall
    nr = 0; nf = 0;
    fork
      begin @(negedge clk); ui[1] = 1; repeat (10) @(negedge clk); ui[1] = 0; end
      begin repeat (24) begin @(posedge clk); #1 if (rise[1]) nr = nr + 1; if (fall[1]) nf = nf + 1; end end
    join
    if (nr != 1 || nf != 1) begin $display("FAIL filtered pulse rise %0d fall %0d", nr, nf); err = err + 1; end
    // invert on ui2: pad 0 reads lvl 1
    repeat (4) @(negedge clk); if (lvl[2] !== 1'b1) begin $display("FAIL invert"); err = err + 1; end
    // out pin uo0 (pin 5, word 1 nibble 1): follows o_val after 1 clock
    o_val[0] = 1; repeat (2) @(negedge clk);
    if (uo !== 0 || uio_oe !== 0 || uio_out !== 0) begin $display("FAIL pins enable off"); err = err + 1; end
    en = 1; wr(6, 16'h0000);
    // flen 1 needs 2 equal samples: 1 clock is filtered, 2 clocks pass
    wr(0, 16'h0410);
    for (i = 1; i <= 2; i = i + 1) begin
      nr = 0;
      fork
        begin @(negedge clk); ui[1] = 1; repeat (i) @(negedge clk); ui[1] = 0; end
        begin repeat (12) begin @(posedge clk); #1 if (rise[1]) nr = nr + 1; end end
      join
      if (nr != i - 1) begin $display("FAIL flen 1, pulse of %0d: %0d rises", i, nr); err = err + 1; end
    end
    if (uo[0] !== 1'b1) begin $display("FAIL out"); err = err + 1; end
    // bidir: uio0 mode 1 (pp), uio1 mode 2 (dyn OE), uio2 mode 3 (open drain), uio3 mode 0 (input)
    wr(3, {4'h0, 4'h0, 4'h0, 4'h0});   // pins 12-15 = uio 0..3 are word 3 -> nibble 0..3
    wr(3, {4'b0000, 4'b1100, 4'b1000, 4'b0100});
    o_val[7] = 1; o_val[8] = 1; o_oe[1] = 0; o_val[9] = 1;
    repeat (2) @(negedge clk);
    if (uio_oe[0] !== 1 || uio_out[0] !== 1) begin $display("FAIL bidir pp"); err = err + 1; end
    if (uio_oe[1] !== 0) begin $display("FAIL bidir dyn OE off"); err = err + 1; end
    o_oe[1] = 1; repeat (2) @(negedge clk);
    if (uio_oe[1] !== 1 || uio_out[1] !== 1) begin $display("FAIL bidir dyn OE on"); err = err + 1; end
    if (uio_oe[2] !== 0) begin $display("FAIL open drain high = released"); err = err + 1; end
    o_val[9] = 0; repeat (2) @(negedge clk);
    if (uio_oe[2] !== 1 || uio_out[2] !== 0) begin $display("FAIL open drain low = driven 0"); err = err + 1; end
    wr(6, 16'h0005); repeat (2) @(negedge clk);   // invert uio0 and uio2
    if (uio_out[0] !== 0 || uio_oe[2] !== 0 || uio_out[1] !== 1) begin $display("FAIL uio invert"); err = err + 1; end
    if (uio_oe[3] !== 0) begin $display("FAIL bidir input mode"); err = err + 1; end
    uio_in[3] = 1; repeat (4) @(negedge clk);
    if (lvl[5 + 3] !== 1 || rb[5 + 3] !== 1) begin $display("FAIL bidir input read"); err = err + 1; end
    if (err == 0) $display("PASS tb_gpio FILT=%0d", FILT); else $display("FAIL %0d errors", err);
    $finish;
  end
endmodule
