// Formal properties of the push hand-shake in tia_fabric (R-PUSH-4, V-32, V-39). prove.py puts the two parts into a copy of the
// module with two more inputs: ws, any slot, and wf, any FIFO. push_gone is free: the pool may take, drop or keep an entry whenever.
// Assumed, and watched in every simulation by tfp_top.v: a slot pushes at most one FIFO per clock, and not while it waits.
`ifdef PART_HEAD
  reg       started = 1'b0, run = 1'b0;                                 // run: a clock without reset lies behind us
  reg [1:0] ws_q;
  reg [3:0] wf_q;
  always @(posedge clk) begin started <= 1'b1; run <= started; ws_q <= ws; wf_q <= wf; end
  always @* begin assume (rst_n == started); assume (wf < 12); if (started) assume (ws == ws_q && wf == wf_q); end
`endif

`ifdef PART_END
  genvar a;
  generate for (a = 0; a < 4; a = a + 1) begin : g_as
    wire [11:0] p = t_push[a*32 +: 12];
    always @* begin assume ((p & (p - 1'b1)) == 0); assume (!(|p && (g_st[a].w1 || g_st[a].own))); end
  end endgenerate

  // the entry that must get the register of FIFO wf: the one of the lowest pushing slot
  wire [3:0]  to = {t_push[96 + wf], t_push[64 + wf], t_push[32 + wf], t_push[wf]};
  wire [1:0]  lo = to[0] ? 2'd0 : to[1] ? 2'd1 : to[2] ? 2'd2 : 2'd3;
  wire [11:0] e_new = {t_push_tag[lo*4 +: 4], t_push_data[lo*8 +: 8]}, e_reg = f_din[wf*12 +: 12];
  wire        stay = f_push[wf] && !push_gone[wf];
  reg         stay_q, to_q;
  reg [11:0]  reg_q, new_q;
  always @(posedge clk) begin stay_q <= stay; to_q <= |to; reg_q <= e_reg; new_q <= e_new; end

  // which FIFO registers hold an entry of slot ws
  wire [11:0] tp = t_push[ws*32 +: 12];
  reg  [11:0] below;                                                      // a lower slot pushes that FIFO too
  integer x;
  always @* begin below = 0; for (x = 0; x < 4; x = x + 1) if (x < ws) below = below | t_push[x*32 +: 12]; end
  reg  [11:0] owned = 0;
  reg         pushed = 0;
  always @(posedge clk) begin
    owned  <= started ? (tp & ~below & ~(f_push & ~push_gone)) | (owned & f_push & ~push_gone) : 12'd0;
    pushed <= started && |tp;
  end

  always @(posedge clk) if (run) begin
    if (stay_q) assert (f_push[wf] && e_reg == reg_q);                    // held: never overwritten, never lost
    if (!stay_q && to_q) assert (f_push[wf] && e_reg == new_q);           // free: the lowest slot's entry goes in, unchanged
    if (!stay_q && !to_q) assert (!f_push[wf]);                           // nothing appears by itself
  end
  always @(posedge clk) if (started) begin
    assert (push_lost[wf] == (to[0] + to[1] + to[2] + to[3] + stay > 3'd1));      // flag exactly when an entry gets no register
    assert ((owned & ~f_push) == 0 && (owned & (owned - 1'b1)) == 0);
    if (|owned) assert (stall[ws]);                                       // the slot waits as long as its entry waits
    if (|tp) assert (stall[ws]);
    if (stall[ws]) assert (|tp || pushed || |owned);                      // and for nothing else: other slots never delay it
  end
  generate for (a = 0; a < 4; a = a + 1) begin : g_own
    always @(posedge clk) if (started && ws == a) begin
      assert (g_st[a].own == |owned);
      if (g_st[a].own) assert (g_st[a].of < 12 && owned[g_st[a].of]);
    end
  end endgenerate
`endif
