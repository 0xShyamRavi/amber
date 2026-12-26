// Formal properties of the FIFO pool. prove.py puts the three parts of this file into a copy of the module fifo_pool, with the
// parameters of the chip and one more input, `who`: any of the 24 requests. The SRAM is cut: its output is free. Everything an
// input can do is allowed, any push, pop and transaction strobe in any clock. Assumed: reset in the first clock, txn_en constant.
`ifdef PART_HEAD
  reg       started = 1'b0;
  reg [4:0] who_q;
  reg [3:0] ten_q;
  always @(posedge clk) begin started <= 1'b1; who_q <= who; ten_q <= txn_en[3:0]; end
  always @* begin
    assume (rst_n == started); assume (who < 24); assume (txn_en[11:4] == 0);
    if (started) assume (who == who_q && txn_en[3:0] == ten_q);
  end
`endif

`ifdef PART_TXN
  // ---- inside g_txn of FIFOs 0-3: released <= popped <= prefetched <= committed <= written
  wire [10:0] up = rp - rcr, ud = rd - rcr, uk = wcr - rcr, ua = wr - rcr;
  always @(posedge clk) if (started && T) begin
    assert (up <= ud && ud <= uk && uk <= ua && ua <= 64);
    assert (ud - up == cnt + infl);                       // what was fetched and not popped is in the skid or on its way
  end
`endif

`ifdef PART_END
  // ---- V-38: a request that stays up is granted after at most 23 clocks of waiting
  wire       mine = req[who], got = any && gidx == who;
  wire [5:0] dist = who >= rr ? who - rr : who + 6'd24 - rr;      // steps from the round-robin pointer to the request
  reg  [5:0] waited = 0;
  always @(posedge clk) waited <= started && mine && !got ? (waited == 6'd63 ? waited : waited + 1'b1) : 6'd0;
  always @(posedge clk) if (started) begin
    assert (rr < 24);
    if (mine) assert (waited + dist <= 23);
    assert (waited <= `BOUND);
    assert (any == |req);                                             // no idle clock while something waits
    if (any) assert (req[gidx]);                                    // only a request is granted
    assert ((push_ready & (push_ready - 1'b1)) == 0 && (push_ready & ~push) == 0 && (push_ready & full) == 0);
  end

  // ---- pointers of every FIFO: distances behind the write pointer, modulo 2^(AW+1)
  generate for (f = 0; f < 12; f = f + 1) begin : g_p
    localparam [10:0] SIZE = 11'd64;
    wire [10:0] wr = g_fifo[f].wr, rd = g_fifo[f].rd, wc = g_fifo[f].wc, rc = g_fifo[f].rc;
    wire [10:0] uw = wr - rc, uc = wc - rc, ur = rd - rc;
    wire [1:0]  held = g_fifo[f].cnt + g_fifo[f].infl;
    always @(posedge clk) if (started) begin
      assert (uw <= SIZE);                                                // never more entries than space
      assert (uc <= uw);                                                  // visible entries were written
      assert (ur <= uc);                                                  // nothing is read that is not visible
      assert (held <= 2'd1);                                            // a prefetch always has a place to land
      if (g_fifo[f].infl) assert (rf_v && rf_f == f);
      if (rf_v && rf_f == f) assert (g_fifo[f].infl);
    end
  end endgenerate
`endif
