// push_hold: an entry is held until `gone`, a new one is taken in the clock the old one leaves, and one that
// arrives while the old one stays is reported as lost. Random traffic against a one-entry model.
module tb_push_hold;
  reg clk = 0, rst_n = 0, in_v = 0, gone = 0; reg [11:0] d = 0;
  wire push, lost; wire [11:0] q;
  reg mv = 0; reg [11:0] mq = 0;
  integer t, err = 0, n_lost = 0, n_out = 0;
  always #5 clk = ~clk;
  push_hold dut (.clk(clk), .rst_n(rst_n), .in_v(in_v), .d(d), .gone(gone), .push(push), .q(q), .lost(lost));
  initial begin
    repeat (2) @(negedge clk); rst_n = 1;
    for (t = 0; t < 5000; t = t + 1) begin
      in_v = $urandom % 3 == 0; d = $urandom; gone = push && $urandom % 3 == 0;
      #1;
      if (push !== mv || (mv && q !== mq) || lost !== (in_v && mv && !gone)) begin
        if (err < 5) $display("FAIL t=%0d push %b/%b q %h/%h lost %b", t, push, mv, q, mq, lost);
        err = err + 1;
      end
      if (lost) n_lost = n_lost + 1; if (gone) n_out = n_out + 1;
      if (in_v && !(mv && !gone)) begin mv = 1; mq = d; end else if (gone) mv = 0;
      @(negedge clk);
    end
    if (err == 0 && n_lost > 100 && n_out > 100) $display("PASS tb_push_hold (%0d taken, %0d lost)", n_out, n_lost);
    else $display("FAIL tb_push_hold: %0d errors", err);
    $finish;
  end
endmodule
