// A5 self-check for tia_events: random pulses / consumes / clears against a model.
`timescale 1ns/1ps
module tb_tia_events;
  parameter NEV = 16;
  parameter MODE = 1;
  parameter OVF = 1;
  reg clk = 0, rst_n = 0, ovf_clr = 0, cfg_we = 0;
  reg [NEV-1:0] lm = 0, cfg_wdata = 0;
  reg go = 0;
  reg [NEV-1:0] ev_in = 0, consume = 0, evclr = 0, kill = 0;
  wire [NEV-1:0] ev_q, ovf;
  reg [NEV-1:0] m = 0, mo = 0;
  integer t, errors = 0;
  always #5 clk = ~clk;
  tia_events #(.NEV(NEV), .MODE(MODE), .OVF(OVF)) dut (.clk(clk), .rst_n(rst_n), .ev_in(ev_in),
    .consume(consume), .evclr(evclr), .kill(kill), .mode(), .ovf_clr(ovf_clr), .cfg_we(cfg_we), .cfg_wdata(cfg_wdata), .ev_q(ev_q), .ovf(ovf));
  initial begin
    repeat (2) @(posedge clk); #1 rst_n = 1;
    if (MODE == 2) begin   // mode word: random mix of latched and level positions
      lm = {$urandom, $urandom};
      cfg_wdata = lm; cfg_we = 1; @(posedge clk); #1 cfg_we = 0;
    end
    for (t = 0; t < 500; t = t + 1) begin
      ev_in = {$urandom, $urandom} & {$urandom, $urandom}; consume = {$urandom, $urandom} & {$urandom, $urandom};
      evclr = {$urandom, $urandom} & {$urandom, $urandom} & {$urandom, $urandom};
      kill = evclr & {$urandom, $urandom};
      ovf_clr = ($urandom % 50) == 0;
      if (MODE == 1) begin
        mo = ovf_clr ? 0 : (mo | (ev_in & m & ~consume & ~evclr));
        m = ev_in | (m & ~(consume | evclr));
      end else if (MODE == 2) begin
        go = ovf_clr ? 0 : (go | |(ev_in & ~kill & m & lm & ~consume & ~evclr));
        m = (ev_in & ~(kill & lm)) | (m & ~(consume | evclr) & lm);
      end else m = ev_in;
      @(posedge clk); #1;
      if (ev_q !== m || (MODE == 1 && OVF && ovf !== mo) || (MODE == 2 && ovf[0] !== go)) begin
        if (errors < 5) $display("FAIL t=%0d ev_q %h want %h ovf %h want %h", t, ev_q, m, ovf, mo);
        errors = errors + 1;
      end
    end
    if (errors == 0) $display("PASS tb_tia_events NEV=%0d MODE=%0d OVF=%0d", NEV, MODE, OVF);
    else $display("FAIL tb_tia_events: %0d errors", errors);
    $finish;
  end
endmodule
