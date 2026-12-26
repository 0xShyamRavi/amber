// DV wrapper: tia_top + tia_fabric + fifo_pool, parameterised and wired as in
// tt_um_0xshyamravi_amber. Operators, pins and host are replaced by plain input ports.
// `obs*` collect the registered state, so that the bench reads it with a few calls per clock.
module tfp_top (
  input          clk, rst_n, start, ovf_clr,
  input  [3:0]   halt_req,
  input          cfg_we,
  input  [10:0]  cfg_addr,
  input  [63:0]  cfg_wdata,
  input  [34:0]  op_ev,
  input  [31:0]  gp_src,
  input  [31:0]  caps,
  input  [11:0]  x_push,
  input  [143:0] x_din,
  input  [11:0]  x_pop,
  input  [11:0]  x_wc, x_wd, x_rr, x_rw,
  input          rf_init,          // pulse: load what has no reset: registers from rf_val, FIFO heads with 0
  input  [255:0] rf_val,
  input  [3:0]   txn_off,          // transaction enable, inverted: 0 = on, as in G1
  // comb, this clock
  output [3:0]   o_fire,           // a rule fires in this clock (evaluation)
  output [7:0]   o_idx,
  output [11:0]  o_push_ready,
  output [11:0]  o_gone,           // the producer's entry on x_push is stored, dropped or discarded
  output reg [11:0] o_drop,        // drop flags
  output [31:0]  o_cmd,
  // registered state
  output [3:0]   o_ack,
  output [19:0]  o_state,
  output [11:0]  o_empty, o_full, o_fpush, o_fpop,
  output [143:0] o_dout, o_fdin,
  output [63:0]  o_evq, o_evin,
  output         o_ovf,
  output [255:0] o_regs,
  output [31:0]  o_flags,
  output [171:0] o_eng,
  output [159:0] o_fab,
  output [395:0] o_ptr
);
  wire [127:0] t_pop, t_push, t_cmd;
  wire [31:0]  t_pd;
  wire [63:0]  f_ev_in, f_ftag, f_ext;
  wire [15:0]  f_fne;
  wire [3:0]   t_fire, t_ready, t_setctx;
  wire [19:0]  t_ctxv;
  wire [79:0]  t_act_a;
  wire [31:0]  t_act_b;
  wire         t_busy;
  wire [11:0]  q_push, q_pop;
  wire [143:0] q_din;
`ifdef TIA2                                   // RTL with R-ISA and R-HA: head entries, tags, transactions
  wire [15:0]  t_ptag, f_txn;
  wire [63:0]  t_txn;
  wire [11:0]  ha_mode, q_land;
`else
  wire [15:0]  f_txn = 16'd0;
`endif
`ifdef PUSH                                   // RTL with R-PUSH and R-TXN; the glue logic below is that of the chip top
  wire [3:0]   t_stall;
  wire [11:0]  f_lost, q_discard, q_rewound;
  wire [11:0]  q_gone = o_push_ready | o_full | q_discard;
  assign o_gone = ((o_push_ready | (o_full & 12'hf0f)) & ~o_fpush) | q_discard;       // 4-7: the host waits
  wire [11:0]  q_lost = ((o_fpush | (x_push & 12'hf0f)) & o_full) | f_lost;
  always @(posedge clk or negedge rst_n) if (!rst_n) o_drop <= 0; else o_drop <= (ovf_clr ? 12'd0 : o_drop) | q_lost;
`else
  assign o_gone = o_push_ready;
  always @* o_drop = 0;
`endif
  wire [11:0]  q_rewind = x_rw | {8'd0, f_txn[15:12]};

  tia_top #(.SLOTS(4), .WIN(4), .CFGL(2), .NPSV(32'h08081010), .ICG(1)) u_t (.clk(clk), .rst_n(rst_n),
    .start(start), .halt_req(halt_req), .halt_ack(o_ack), .cfg_we(cfg_we), .cfg_addr({1'b0, cfg_addr}),
    .cfg_wdata(cfg_wdata), .ev_in(f_ev_in), .ftag(f_ftag), .fne(f_fne), .ext(f_ext), .ovf_clr(ovf_clr),
`ifdef TIA2
`ifdef PUSH
    .stall(t_stall), .rewind(q_rewound[3:0]),
`else
    .rewind(q_rewind[3:0]),
`endif
    .heads(o_dout), .ha_mode(ha_mode), .push_tag(t_ptag), .txn(t_txn),
`endif
    .act_a(t_act_a), .act_b(t_act_b), .fire_valid(t_fire), .cur_state(o_state), .ready(t_ready),
    .busy(t_busy), .push_data(t_pd), .pop(t_pop), .push(t_push), .cmd(t_cmd), .setctx(t_setctx),
    .ctxv(t_ctxv), .ev_ovf(o_ovf));

  tia_fabric #(.SLOTS(4), .NF(12), .NOE(35), .NSEL(16), .NSRC(32), .NME(1), .REG(1), .REGCMD(0), .LATCH(2)) u_fab (
    .clk(clk), .rst_n(rst_n), .t_pop(t_pop), .t_push(t_push), .t_cmd(t_cmd), .t_push_data(t_pd),
`ifdef TIA2
    .t_push_tag(t_ptag), .t_txn(t_txn), .f_txn(f_txn), .f_land(q_land), .ha_mode(ha_mode), .start(start),
`endif
`ifdef PUSH
    .push_gone(q_gone), .stall(t_stall), .push_lost(f_lost),
`endif
    .f_push(o_fpush), .f_pop(o_fpop), .f_din(o_fdin), .cmd(o_cmd),
    .cfg_we(cfg_we && cfg_addr[10:4] == 7'h58), .cfg_addr(cfg_addr[3:0]), .cfg_wdata(cfg_wdata[4:0]),
    .op_ev(op_ev), .gp_src(gp_src), .misc_ev(|o_full), .f_empty(o_empty), .f_dout(o_dout), .caps(caps),
    .ev_in(f_ev_in), .ftag(f_ftag), .ext(f_ext), .fne(f_fne));

  fifo_pool #(.NF(12), .MODE(0), .TXN(1), .TXNM(12'h00f), .PART(1), .SKID(1)) u_pool (.clk(clk), .rst_n(rst_n),
    .cfg_we(1'b0), .cfg_addr(5'd0), .cfg_wdata(16'd0), .push(q_push), .din(q_din), .push_ready(o_push_ready),
    .full(o_full), .pop(q_pop), .dout(o_dout), .empty(o_empty), .wcommit(x_wc | {8'd0, f_txn[3:0]}),
`ifdef TIA2
    .head_land(q_land),
`endif
`ifdef PUSH
    .txn_en({8'd0, ~txn_off}), .discard(q_discard), .rewound(q_rewound),
`endif
    .wdrop(x_wd | {8'd0, f_txn[7:4]}), .rrelease(x_rr | {8'd0, f_txn[11:8]}), .rrewind(q_rewind));
  assign q_push = x_push | o_fpush;
  assign q_pop  = x_pop | o_fpop;

  assign o_fire  = u_t.g_fl.u_eng.w_any;
  assign o_idx   = u_t.g_fl.u_eng.w_idx;
  assign o_evq   = u_t.ev_q;
  assign o_evin  = f_ev_in;
  assign o_regs  = u_t.regs;
  assign o_flags = u_t.flags;
  // {act_b, act_a, win_idx, fire_valid, loaded, pend, ready, consume}
  assign o_eng   = {4'd0, t_act_b, t_act_a, u_t.win_idx, t_fire, u_t.g_fl.u_eng.loaded,
                    u_t.g_fl.u_eng.pend, t_ready, 20'd0};
  assign o_fab   = {f_ext, f_ftag, f_fne, 16'd0};
  genvar k, r;
  generate
    for (k = 0; k < 12; k = k + 1) begin : g_k
      assign q_din[k*12 +: 12] = o_fpush[k] ? o_fdin[k*12 +: 12] : x_din[k*12 +: 12];
      always @(posedge rf_init) u_pool.g_fifo[k].sk0 = 12'd0;   // head register: no reset either
      assign o_ptr[k*33 +: 11]      = u_pool.g_fifo[k].wr;
      assign o_ptr[k*33 + 11 +: 11] = u_pool.g_fifo[k].rd;
      assign o_ptr[k*33 + 22 +: 11] = u_pool.g_fifo[k].rc;
    end
    for (k = 0; k < 4; k = k + 1) begin : g_s
      for (r = 0; r < 8; r = r + 1) begin : g_r
        always @(posedge rf_init) u_t.g_act.u_act.g_full.u_rf.g_s[k].g_r[r].q = rf_val[k*64 + r*8 +: 8];
      end
    end
  endgenerate
`ifdef PUSH
  // what formal/fabric_props.v assumes about the engine: one FIFO per push, and no push from a slot that waits
  genvar am;
  generate for (am = 0; am < 4; am = am + 1) begin : g_am
    wire [11:0] p = u_fab.t_push[am*32 +: 12];
    always @(posedge clk) if (rst_n && ((p & (p - 1'b1)) != 0 || (|p && (u_fab.g_st[am].w1 || u_fab.g_st[am].own))))
      $display("ASSUMPTION BROKEN: slot %0d pushes %b at %0t", am, p, $time);
  end endgenerate
`endif
`ifdef DUMP
  initial begin $dumpfile(`DUMP); $dumpvars(0, tfp_top); end
`endif
endmodule
