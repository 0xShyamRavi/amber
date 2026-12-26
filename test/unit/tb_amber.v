// G1 (tt_um_0xshyamravi_amber) wiring smoke test through the real pins: SPI -> config bus -> control (halt /
// quiesce with the real TIA's acks), GPIO raw pads, crossbar 53 x 58 (pin row -> pin column), fabric v2
// event select (GPIO rise -> TIA event position), cmd option (a): pin set / clear, and the cmd doorbell.
`timescale 1ns/1ps
module tb_amber;
  parameter real SCK_NS = 66.7;
  reg clk = 0, rst_n = 0, sck = 0, cs_n = 1, mosi = 0;
  reg [4:0] ui_hi = 0;
  always #8.333 clk = ~clk;
  wire [7:0] uo_out, uio_out, uio_oe;
  tt_um_0xshyamravi_amber dut (.ui_in({ui_hi, mosi, cs_n, sck}), .uo_out(uo_out), .uio_in(8'd0), .uio_out(uio_out),
    .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));
  wire miso = uo_out[7];
  integer errors = 0;
  task check(input [255:0] what, input [63:0] got, input [63:0] want);
    if (got !== want) begin $display("FAIL %0s: got %h want %h", what, got, want); errors = errors + 1; end
    else $display("ok   %0s = %h", what, got);
  endtask
  task xfer(input [7:0] t, output [7:0] r);
    integer k;
    begin
      for (k = 7; k >= 0; k = k - 1) begin
        mosi = t[k]; #(SCK_NS / 2); sck = 1; r[k] = miso; #(SCK_NS / 2); sck = 0;
      end
    end
  endtask
  task cs_lo; begin cs_n = 0; #(SCK_NS); end endtask
  task cs_hi; begin #(SCK_NS / 2); cs_n = 1; #(SCK_NS * 2); end endtask
  reg [7:0] r;
  task wr(input [11:0] a, input [63:0] d);
    integer i;
    begin
      cs_lo; xfer({4'd1, a[11:8]}, r); xfer(a[7:0], r); xfer(8'd7, r);
      for (i = 0; i < 8; i = i + 1) xfer(d[8*i +: 8], r);
      cs_hi;
    end
  endtask
  task rd(input [11:0] a, output [63:0] d);
    integer i;
    begin
      cs_lo; xfer({4'd2, a[11:8]}, r); xfer(a[7:0], r); xfer(8'd7, r); xfer(8'd0, r);
      for (i = 0; i < 8; i = i + 1) begin xfer(8'd0, r); d[8*i +: 8] = r; end
      cs_hi;
    end
  endtask
  // event position 47 = NOE (35) + NF (12) + 0: event-select slot 0
  reg ev_seen = 0;
  always @(posedge clk) if (dut.u_fab.ev_in[47] === 1'b1) ev_seen <= 1;
  reg [63:0] d;
  integer m;
  initial begin
    for (m = 0; m < 256; m = m + 1) begin
      dut.u_pool.g_m0.u_mem.i_SRAM_1P_behavioral_bm_bist.memory[m] = 48'd0;
      dut.u_t.g_fl.u_eng.u_mem.g_r48.u_rule.i_SRAM_1P_behavioral_bm_bist.memory[m] = 48'd0;
    end
    #100 rst_n = 1;
    repeat (20) @(posedge clk);
    rd(12'h920, d); check("status after reset", d[19:0], 20'h00100);
    check("no pin driven after reset", {uio_oe, uio_out, uo_out[6:0]}, 23'd0);
    wr(12'h910, 64'h104);                                   // CTRL: global halt, guard on, pins off
    repeat (20) @(posedge clk);
    rd(12'h920, d); check("quiesced (real TIA acks)", d[17], 1'b1);
    for (m = 0; m < 7; m = m + 1) wr(12'h900 + m, 64'h0);   // GPIO: inputs, no filter, out pins plain
    wr(12'h908, 64'h0); wr(12'h909, 64'h0);                 // codecs off
    wr(12'h907, 64'h0);                                     // pin set/clear: all pins from the crossbar
    repeat (10) @(posedge clk);
    wr(12'h910, 64'h304);                                   // pins on, still halted
    // crossbar: column 0 (uo_out[0]) <- row 0 (ui_in[3] level)
    wr(12'h800, 64'd0);
    ui_hi = 5'h01; repeat (10) @(posedge clk);
    rd(12'h923, d); check("GPIO raw pads", d[4:0], 5'h01);
    check("uo_out[0] follows ui_in[3] through the crossbar", uo_out[0], 1'b1);
    ui_hi = 5'h00; repeat (10) @(posedge clk);
    check("uo_out[0] low again", uo_out[0], 1'b0);
    // fabric v2 event select: position 0 <- source 0 (GPIO rise of pin row 0 = ui_in[3])
    wr(12'h580, 64'd0);
    repeat (4) @(posedge clk);
    ev_seen = 0;
    ui_hi = 5'h01; repeat (12) @(posedge clk);
    check("ui_in[3] rise -> TIA event position 47", ev_seen, 1'b1);
    ui_hi = 5'h00; repeat (8) @(posedge clk);
    // cmd option (a): pin set / clear on uo_out[0]; cmd lines forced at the TIA's cmd outputs
    wr(12'h907, 64'h1);                                     // pin 0 takes its set/clear state
    repeat (4) @(posedge clk);
    force dut.t_cmd = 128'h1;                               // slot 0 cmd[0] = set pin 0
    @(posedge clk); #1 release dut.t_cmd;
    repeat (6) @(posedge clk);
    check("pin set by cmd[0]", uo_out[0], 1'b1);
    force dut.t_cmd = 128'h8000;                            // cmd[15] = clear pin 0
    @(posedge clk); #1 release dut.t_cmd;
    repeat (6) @(posedge clk);
    check("pin cleared by cmd[15]", uo_out[0], 1'b0);
    force dut.t_cmd = 128'h8000_0000_0000_0000_0000_0000_0000_0000;   // slot 3 cmd[31] = doorbell
    #1 check("doorbell cmd[31] (combinational)", dut.f_cmd[31], 1'b1);
    @(posedge clk); #1 release dut.t_cmd;
    repeat (4) @(posedge clk);
    wr(12'h910, 64'h300);                                   // release halt
    repeat (20) @(posedge clk);
    rd(12'h920, d); check("status released", d[19:0], 20'h80100);   // guard on, pins on, no guard error
    if (errors == 0) $display("PASS tb_amber"); else $display("FAILED tb_amber: %0d errors", errors);
    $finish;
  end
endmodule
