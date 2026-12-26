// Amber: a programmable protocol emulator (Tiny Tapeout top level).
//
//   host SPI -> config bus -> every block's config words
//   pins <-> crossbar <-> stream operators (timers, SerDes, run counters, glue, linear, matcher, FSM)
//   TIA (triggered-instruction engine) <-> fabric <-> operators, FIFO pool, pins
//
// Crossbar: 53 rows x 58 columns, one context.
//   rows     0-12 the 13 pin levels (5 ui_in + 8 uio), then operator outputs and spill rows
//   columns  0-14 pin values (7 uo + 8 uio), 15-18 output enables of uio[4..7], 19-57 operators
// TIA command lines reach the operators through the local input muxes (4 command lines per mux) and
// the 15 output pins through pin set / clear (set = cmd[p], clear = cmd[15 + p]). cmd[31] = doorbell.
//
// Config words decoded here (the full map is in config/amber_cfg.v):
//   0x580-0x58F  event select: word p picks the source of TIA event position p
//   0x840-0x87F  no crossbar column: ignored
//   0x907        pin set / clear enable: bit p gives pin p to its set / clear flop
//   CTRL bit 3   clears the event-overflow flag (pulse)
// uio[3:0] (the codec pairs) share the output-enable columns of uio[7:4]: uio[k] uses the column of
// uio[4 + k], which the codecs also take as their transmit enable.
module tt_um_0xshyamravi_amber #(
  parameter ICG = 1
) (
  input  [7:0] ui_in, output [7:0] uo_out, input [7:0] uio_in, output [7:0] uio_out,
  output [7:0] uio_oe, input ena, input clk, input rst_n);

  localparam L2 = 2;
  wire rst_n_s;
  // ---------------- pin layer (R1, R2, R7) ----------------
  wire sck, cs_n, mosi, miso, miso_oe;
  wire [14:0] p_val; wire [7:0] p_oe;
  wire [12:0] p_lvl, p_rise, p_fall, p_rb;
  wire [5:0]  c_ev;
  wire [32:0] we;
  wire        pins_en;
  wire [10:0] ca11;
  wire [63:0] cw64;
  amber_pins #(.NCODEC(2), .FILT(1), .LATCH(L2)) u_pins (.clk(clk), .rst_n(rst_n_s), .ui_in(ui_in),
    .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out), .uio_oe(uio_oe), .sck(sck), .cs_n(cs_n),
    .mosi(mosi), .miso(miso), .pins_en(pins_en), .gpio_we(we[7] && ca11[2:0] != 3'd7), .codec_we(we[9:8]), .cfg_addr(ca11[2:0]),
    .cfg_wdata(cw64[15:0]), .o_val(p_val), .o_oe(p_oe), .lvl(p_lvl), .rise(p_rise), .fall(p_fall),
    .rb(p_rb), .codec_ev(c_ev));

  // ---------------- host SPI and config bus (R3) ----------------
  wire        h_we, h_re, irq;
  wire [11:0] h_addr;
  wire [63:0] h_wdata, h_rdata;
  wire [7:0]  h_push, h_pop;
  wire [11:0] h_push_data;
  wire [7:0]  h_push_ready, h_full, h_empty;
  wire [95:0] h_pop_data;
  wire [7:0]  irq_src;
  host_spi #(.NP(8), .NPU(4)) u_spi (.clk(clk), .rst_n(rst_n_s), .sck(sck), .cs_n(cs_n), .mosi(mosi),
    .miso(miso), .miso_oe(miso_oe), .cfg_we(h_we), .cfg_re(h_re), .cfg_addr(h_addr), .cfg_wdata(h_wdata),
    .cfg_rdata(h_rdata), .push(h_push), .push_data(h_push_data), .push_ready(h_push_ready), .full(h_full),
    .pop(h_pop), .pop_data(h_pop_data), .empty(h_empty), .irq_src(irq_src), .irq(irq));

  wire [32:0]  we_raw;
  wire [511:0] rd_words;
  amber_cfg #(.WD(64), .PIPE(0)) u_cfg (.clk(clk), .rst_n(rst_n_s), .h_we(h_we), .h_re(h_re),
    .h_addr(h_addr), .h_wdata(h_wdata), .h_rdata(h_rdata), .we(we_raw), .addr(ca11), .wdata(cw64),
    .rd_words(rd_words));
  wire [5:0]  ca = ca11[5:0];
  wire [15:0] cw = cw64[15:0];

  // ---------------- control block (R6) ----------------
  wire        t_start, quiesced, t_ovf;
  wire [3:0]  t_hreq, t_hack;
  wire [31:0] c_status;
  wire [31:0] f_cmd;
  wire [11:0] q_full;
  amber_ctrl #(.SLOTS(4), .NREG(33)) u_ctrl (.clk(clk), .rst_n_pin(rst_n),
    .rst_sync_n(rst_n_s), .ctrl_we(we_raw[10]), .ctrl_wdata(cw), .start(t_start), .halt_req(t_hreq),
    .halt_ack(t_hack), .quiesced(quiesced), .pins_en(pins_en), .cfg_addr(ca11), .cfg_we_in(we_raw), .cfg_we_out(we), .gp_ev(|{p_rise, p_fall}),
    .codec_ev(|c_ev), .pool_full(|q_full), .ev_ovf(t_ovf), .doorbell(f_cmd[31]), .irq_src(irq_src),
    .status(c_status));
  reg ovf_clr;
  always @(posedge clk or negedge rst_n_s) if (!rst_n_s) ovf_clr <= 0; else ovf_clr <= we_raw[10] && cw[3];

  // ---------------- crossbar ----------------
  wire [52:0] xi;
  wire [57:0] xo;
  xbar #(.M(53), .N(58), .C(1), .LATCH(L2), .OREG(0)) u_xb (.clk(clk), .cfg_we(we[1] && !ca11[6]), .cfg_addr(ca),
    .cfg_wdata(cw[5:0]), .ctx(1'b0), .in(xi), .out(xo));
  localparam X0 = 19;     // first operator column

  // ---------------- local muxes ----------------
  wire [271:0] li_src;
  wire [33:0]  li;
  op_lmux #(.NM(34), .NS(8), .LATCH(L2)) u_lmi (.clk(clk), .cfg_we(we[4]), .cfg_addr({1'b0, ca[2:0]}),
    .cfg_wdata(cw), .src(li_src), .y(li));
  wire [79:0] lo_src;
  wire [9:0]  lo;
  op_lmux #(.NM(10), .NS(8), .LATCH(L2)) u_lmo (.clk(clk), .cfg_we(we[5]), .cfg_addr(ca[3:0]),
    .cfg_wdata(cw), .src(lo_src), .y(lo));

  // ---------------- operators ----------------
  wire tick;
  op_presc #(.W(8), .LATCH(L2)) u_presc (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[17]), .cfg_addr(ca[3:0]),
    .cfg_wdata(cw), .tick(tick));

  wire [2:0]  t_so [0:5];
  wire [1:0]  t_ev [0:5];
  wire [15:0] t_cap [0:5];
  wire [1:0]  t_si [0:5];
  wire [2:0]  s_so [0:3];
  wire [1:0]  s_ev [0:3];
  wire [2:0]  s_si [0:3];
  wire [31:0] s_rx [0:3];
  wire [3:0]  s_rxv, s_txt, s_hv, s_lost;      // hv / hd: received entries waiting for the pool
  wire [11:0] s_hd [0:3];
  wire [5:0]  t_cpush, t_clost;
  wire [11:0] t_cent [0:5];
  wire [1:0]  r_so [0:3];
  wire [1:0]  r_ev [0:3];
  wire [1:0]  r_si [0:3];
  wire [11:0] g_si;
  wire [5:0]  g_so;
  wire [2:0]  ln_so, ln_ev, pm_so, pm_ev;
  wire [2:0]  ln_si [0:2];
  wire [1:0]  pm_si [0:2];
  wire [3:0]  pm_tag [0:2];
  wire [2:0]  pm_cb, pm_cm;
  wire [3:0]  f_so, f_si;
  wire        f_ev;

  wire [11:0]  q_push, q_pop, q_pr, q_empty;
  wire [143:0] q_din, q_dout;
  // operators leave the FIFOs alone from a reset until the TIA start: what they do while the host still
  // loads would fill or drain them (a halt does not close the gate again)
  reg          started;
  always @(posedge clk or negedge rst_n_s) if (!rst_n_s) started <= 1'b0; else if (t_start) started <= 1'b1;
  wire [11:0]  q_gone, op_gone, f_lost;        // see the FIFO pool below
  reg  [11:0]  q_wc, q_wd, q_rr, q_rw;

  genvar k;
  generate
    for (k = 0; k < 6; k = k + 1) begin : g_t
      op_timer #(.CAP(k < 2), .LATCH(L2)) u (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[11 + k]),
        .cfg_addr(ca[3:0]), .cfg_wdata(cw), .tick(tick), .sin(t_si[k]), .sout(t_so[k]), .ev(t_ev[k]), .cap(t_cap[k]),
        .cap_en(started), .cap_gone(k < 2 && op_gone[8 + (k & 1)]), .cap_push(t_cpush[k]), .cap_entry(t_cent[k]), .cap_lost(t_clost[k]));
    end
    for (k = 0; k < 4; k = k + 1) begin : g_s
      op_serdes #(.WMAX(32), .FULL(1), .LATCH(L2)) u (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[18 + k]),
        .cfg_addr(ca[3:0]), .cfg_wdata(cw), .sin(s_si[k]), .sout(s_so[k]), .ev(s_ev[k]),
        .tx_word({20'd0, q_dout[(4 + k)*12 +: 12]}), .tx_valid(!q_empty[4 + k] && started), .tx_take(s_txt[k]),
        .rx_word(s_rx[k]), .rx_valid(s_rxv[k]));
      push_hold #(.W(12)) u_rxh (.clk(clk), .rst_n(rst_n_s), .in_v(s_rxv[k] && started), .d(s_rx[k][11:0]),
        .gone(op_gone[k]), .push(s_hv[k]), .q(s_hd[k]), .lost(s_lost[k]));
      op_run #(.CNT(16), .NW(16), .FULL(1), .LATCH(L2), .OREG(1)) u_r (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[22 + k]),
        .cfg_addr(ca[3:0]), .cfg_wdata(cw), .sin(r_si[k]), .sout(r_so[k]), .ev(r_ev[k]));
    end
    for (k = 0; k < 3; k = k + 1) begin : g_l
      op_lin #(.W(32), .FULL(1), .LATCH(L2), .OREG(1)) u (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[27 + k]),
        .cfg_addr(ca[3:0]), .cfg_wdata(cw), .sin(ln_si[k]), .sout(ln_so[k]), .ev(ln_ev[k]));
      op_pm #(.W(32), .CHAIN(1), .LATCH(L2)) u_p (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[30 + k]),
        .cfg_addr(ca[3:0]), .cfg_wdata(cw), .sin(pm_si[k]), .sout(pm_so[k]), .ev(pm_ev[k]), .tag(pm_tag[k]),
        .chain_bit_in(k == 0 ? 1'b0 : pm_cb[(k == 0) ? 0 : k - 1]),
        .chain_match_in(k == 0 ? 1'b0 : pm_cm[(k == 0) ? 0 : k - 1]),
        .chain_bit_out(pm_cb[k]), .chain_match_out(pm_cm[k]));
    end
  endgenerate

  op_glue #(.NC(6), .LOC(1), .FULL(1), .LATCH(L2), .OREG(1)) u_glue (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[26]),
    .cfg_addr(ca[3:0]), .cfg_wdata(cw), .sin(g_si), .sout(g_so));

  op_tfsm #(.OW(4), .NDS(2), .FULL(1), .LATCH(L2)) u_fsm (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[3]),
    .cfg_addr(ca[1:0]), .cfg_wdata(cw), .tbl_we(we[2]), .tbl_addr(ca), .tbl_wdata(cw), .sin(f_si),
    .sout(f_so), .ev(f_ev));

  // ---------------- crossbar rows (sources), 53 ----------------
  // 0-12 pin levels, 13-18 timer lead, 19-22 SerDes dout, 23-26 run dout (OREG), 27-32 glue (OREG),
  // 33-35 linear (OREG), 36-38 matcher, 39-42 FSM out, 43-52 spill rows (registered here: secondary
  // outputs such as run sstb are combinational)
  reg [9:0] lo_q;
  always @(posedge clk or negedge rst_n_s) if (!rst_n_s) lo_q <= 0; else lo_q <= lo;
  assign xi = {lo_q, f_so, pm_so, ln_so, g_so,
               r_so[3][0], r_so[2][0], r_so[1][0], r_so[0][0],
               s_so[3][0], s_so[2][0], s_so[1][0], s_so[0][0],
               t_so[5][0], t_so[4][0], t_so[3][0], t_so[2][0], t_so[1][0], t_so[0][0], p_lvl};

  // ---------------- crossbar columns (sinks), 58 ----------------
  // 0-14 pin values, 15-18 OE uio[4..7], then (X0 +) 0-5 timer edge, 6-9 SerDes din, 10-13 run din,
  // 14-19 glue x0, 20-22 linear din, 23-25 matcher din, 26-28 FSM code, 29-38 spill columns
  wire [1:0] sp [0:4];
  generate
    for (k = 0; k < 5; k = k + 1) begin : g_sp
      assign sp[k] = xo[X0 + 29 + 2*k +: 2];
    end
  endgenerate

  // cmd lines on the local input muxes (option a): mux j sees cmd[(4j + i) mod 32], i = 0..3
  function [3:0] cmd4; input integer j; input [31:0] c; integer i; begin
    for (i = 0; i < 4; i = i + 1) cmd4[i] = c[(4*j + i) % 32]; end endfunction

  // local input mux index: li[j] = {cmd x4, sp1, sp0, B, A}[sel]
  // lanes L = 0..3: j = 5L+0 timer trigger, +1 SerDes tick, +2 SerDes ctl, +3 run tick, +4 glue x1
  // 20-22 linear strobe, 23-25 linear init, 26-28 matcher strobe (lanes 0-2)
  // 29-30 control timers' trigger, 31-32 control glue x1, 33 FSM dwell
  generate
    for (k = 0; k < 4; k = k + 1) begin : g_ln
      wire act = s_so[k][2], stb = s_so[k][1], lead = t_so[2 + k][0], lvl = t_so[2 + k][2];
      assign li_src[(5*k+0)*8 +: 8] = {cmd4(5*k+0, f_cmd), sp[k], f_so[k], act};
      assign li_src[(5*k+1)*8 +: 8] = {cmd4(5*k+1, f_cmd), sp[k], tick, lead};
      assign li_src[(5*k+2)*8 +: 8] = {cmd4(5*k+2, f_cmd), sp[k], f_so[k], lvl};
      assign li_src[(5*k+3)*8 +: 8] = {cmd4(5*k+3, f_cmd), sp[k], lead, stb};
      assign li_src[(5*k+4)*8 +: 8] = {cmd4(5*k+4, f_cmd), sp[k], stb, r_so[k][0]};
      assign t_si[2 + k] = {li[5*k+0], xo[X0 + 2 + k]};
      assign s_si[k] = {li[5*k+2], li[5*k+1], xo[X0 + 6 + k]};
      assign r_si[k] = {li[5*k+3], xo[X0 + 10 + k]};
      assign g_si[2*k +: 2] = {li[5*k+4], xo[X0 + 14 + k]};
      assign lo_src[(2*k)*8 +: 8]   = {t_ev[2 + k][0], r_so[k][1], s_so[k][2:1], t_so[2 + k][2:1], s_ev[k][0], r_ev[k][0]};
      assign lo_src[(2*k+1)*8 +: 8] = {t_ev[2 + k][0], r_so[k][1], s_so[k][2:1], t_so[2 + k][2:1], s_ev[k][0], r_ev[k][0]};
    end
    for (k = 0; k < 3; k = k + 1) begin : g_lm
      wire stb = s_so[k][1], act = s_so[k][2], sst = r_so[k][1];
      assign li_src[(20+k)*8 +: 8] = {cmd4(20+k, f_cmd), sp[k], sst, stb};
      assign li_src[(23+k)*8 +: 8] = {cmd4(23+k, f_cmd), sp[k], f_so[k], act};
      assign li_src[(26+k)*8 +: 8] = {cmd4(26+k, f_cmd), sp[k], sst, stb};
      assign ln_si[k] = {li[23+k], li[20+k], xo[X0 + 20 + k]};
      assign pm_si[k] = {li[26+k], xo[X0 + 23 + k]};
    end
    for (k = 0; k < 2; k = k + 1) begin : g_ct
      assign li_src[(29+k)*8 +: 8] = {cmd4(29+k, f_cmd), sp[4], tick, f_so[k]};
      assign li_src[(31+k)*8 +: 8] = {cmd4(31+k, f_cmd), sp[4], f_ev, t_so[k][0]};
      assign t_si[k] = {li[29+k], xo[X0 + k]};
      assign g_si[2*(4+k) +: 2] = {li[31+k], xo[X0 + 18 + k]};
    end
  endgenerate
  assign li_src[33*8 +: 8] = {cmd4(33, f_cmd), sp[4], t_so[1][0], t_so[0][0]};
  assign f_si = {li[33], xo[X0 + 26 +: 3]};
  assign lo_src[64 +: 8] = {t_ev[0][0], t_ev[1][0], t_so[0][2:1], t_so[1][2:1], tick, f_ev};
  assign lo_src[72 +: 8] = {t_ev[0][0], t_ev[1][0], t_so[0][2:1], t_so[1][2:1], tick, f_ev};

  // ---------------- TIA (T1) ----------------
  wire [127:0] t_pop, t_push, t_cmd;
  wire [31:0]  t_pd;
  wire [15:0]  t_ptag, f_txn;
  wire [11:0]  ha_mode, q_land;
  wire [11:0]  q_discard, q_rewound;
  wire [63:0]  t_txn;
  wire [3:0]   t_stall;
  wire [63:0]  f_ev_in, f_ftag, f_ext;
  wire [15:0]  f_fne;
  wire [3:0]   t_fire, t_ready, t_setctx;
  wire [19:0]  t_state, t_ctxv;
  wire [79:0]  t_act_a;
  wire [31:0]  t_act_b;
  wire         t_busy;
  tia_top #(.SLOTS(4), .WIN(4), .CFGL(2), .NPSV(32'h08081010), .ICG(ICG)) u_t (.clk(clk), .rst_n(rst_n_s),
    .start(t_start), .halt_req(t_hreq), .stall(t_stall), .halt_ack(t_hack), .cfg_we(we[0]), .cfg_addr({1'b0, ca11}),
    .cfg_wdata(cw64), .ev_in(f_ev_in), .ftag(f_ftag), .fne(f_fne), .ext(f_ext), .heads(q_dout), .rewind(q_rewound[3:0]), .ha_mode(ha_mode), .ovf_clr(ovf_clr),
    .act_a(t_act_a), .act_b(t_act_b), .fire_valid(t_fire), .cur_state(t_state), .ready(t_ready),
    .busy(t_busy), .push_data(t_pd), .push_tag(t_ptag), .txn(t_txn), .pop(t_pop), .push(t_push), .cmd(t_cmd), .setctx(t_setctx),
    .ctxv(t_ctxv), .ev_ovf(t_ovf));

  // ---------------- TIA <-> operator fabric (R5 v2) ----------------
  wire [11:0]  f_push, f_pop;
  wire [143:0] f_din;
  wire [34:0]  op_ev = {f_ev, pm_ev, ln_ev, r_ev[3], r_ev[2], r_ev[1], r_ev[0], s_ev[3], s_ev[2], s_ev[1], s_ev[0],
                        t_ev[5], t_ev[4], t_ev[3], t_ev[2], t_ev[1], t_ev[0]};
  tia_fabric #(.SLOTS(4), .NF(12), .NOE(35), .NSEL(16), .NSRC(32), .NME(1), .REG(1), .REGCMD(0), .LATCH(L2)) u_fab (
    .clk(clk), .rst_n(rst_n_s), .t_pop(t_pop), .t_push(t_push), .t_cmd(t_cmd), .t_push_data(t_pd),
    .t_push_tag(t_ptag), .t_txn(t_txn), .f_txn(f_txn),
    .push_gone(q_gone), .stall(t_stall), .push_lost(f_lost),
    .f_push(f_push), .f_pop(f_pop), .f_din(f_din), .cmd(f_cmd),
    .cfg_we(we[0] && ca11[10:4] == 7'h58), .cfg_addr(ca11[3:0]), .cfg_wdata(cw64[4:0]),
    .op_ev(op_ev), .gp_src({c_ev, p_fall, p_rise}), .misc_ev(|q_full),
    .f_empty(q_empty), .f_land(q_land), .ha_mode(ha_mode), .start(t_start), .f_dout(q_dout), .caps({t_cap[1], t_cap[0]}),
    .ev_in(f_ev_in), .ftag(f_ftag), .ext(f_ext), .fne(f_fne));

  // ---------------- FIFO pool ----------------
  // 0-3 SerDes rx -> host pop 0-3; 4-7 host push 0-3 -> SerDes tx; 8-9 capture timers, 10-11 free for
  // TIA and host -> host pop 4-7. The fabric (TIA) pushes / pops any FIFO as well.
  // Every producer presents its entry until it is gone: stored, dropped because the FIFO is full (sets the
  // drop flag; the host waits instead) or discarded by a transaction drop. A TIA entry goes first; the
  // operator's or host's entry for the same FIFO waits behind it.
  wire [143:0] q_din_op = {24'd0, t_cent[1], t_cent[0], {4{h_push_data}},
                           s_hd[3], s_hd[2], s_hd[1], s_hd[0]};
  fifo_pool #(.NF(12), .MODE(0), .TXN(1), .TXNM(12'h00f), .PART(1), .SKID(1)) u_pool (.clk(clk), .rst_n(rst_n_s),
    .cfg_we(we[6] && !ca[4]), .cfg_addr(ca[4:0]), .cfg_wdata(cw), .push(q_push), .din(q_din), .push_ready(q_pr),
    .full(q_full), .pop(q_pop), .dout(q_dout), .empty(q_empty), .head_land(q_land), .wcommit(q_wc | {8'd0, f_txn[3:0]}),
    .wdrop(q_wd | {8'd0, f_txn[7:4]}), .rrelease(q_rr | {8'd0, f_txn[11:8]}), .rrewind(q_rw | {8'd0, f_txn[15:12]}),
    .txn_en({8'd0, txn_en}), .discard(q_discard), .rewound(q_rewound));
  // 0x8F4: transaction enable, bit f for FIFO f (0-3); written under halt while the FIFO is empty
  wire [3:0] txn_en;
  tia_store #(.W(4), .LATCH(L2)) u_ten (.clk(clk), .en(we[6] && ca[4:0] == 5'h14), .d(cw[3:0]), .q(txn_en));
  wire [11:0] op_push = {2'b00, t_cpush[1:0], 4'd0, s_hv};
  assign q_push  = op_push | {4'd0, h_push[3:0], 4'd0} | f_push;
  assign q_gone  = q_pr | q_full | q_discard;                // the TIA's entry, when it has one
  assign op_gone = ((q_pr | q_full) & ~f_push) | q_discard;
  // drop flags (sticky, cleared by CTRL bit 3): an entry met a full FIFO or an occupied holding register
  wire [11:0] q_lost = ((f_push | op_push) & q_full) | f_lost | {2'b00, t_clost[1:0], 4'd0, s_lost};
  reg  [11:0] q_drop;
  always @(posedge clk or negedge rst_n_s)
    if (!rst_n_s) q_drop <= 12'd0; else q_drop <= (ovf_clr ? 12'd0 : q_drop) | q_lost;
  generate
    for (k = 0; k < 12; k = k + 1) begin : g_qd
      assign q_din[k*12 +: 12] = f_push[k] ? f_din[k*12 +: 12] : q_din_op[k*12 +: 12];
    end
  endgenerate
  assign q_pop  = {h_pop[7:4], s_txt, h_pop[3:0]} | f_pop;
  assign h_push_ready = {4'd0, q_pr[7:4] & ~f_push[7:4]};   // not when the TIA's entry was the one stored
  assign h_full       = {4'hf, q_full[7:4]};
  assign h_empty      = {q_empty[11:8], q_empty[3:0]};
  assign h_pop_data   = {q_dout[96 +: 48], q_dout[0 +: 48]};

  always @(posedge clk or negedge rst_n_s)
    if (!rst_n_s) begin q_wc <= 0; q_wd <= 0; q_rr <= 0; q_rw <= 0; end
    else begin
      q_wc <= (we[6] && ca[4:2] == 3'b100 && ca[1:0] == 0) ? cw[11:0] : 12'd0;
      q_wd <= (we[6] && ca[4:2] == 3'b100 && ca[1:0] == 1) ? cw[11:0] : 12'd0;
      q_rr <= (we[6] && ca[4:2] == 3'b100 && ca[1:0] == 2) ? cw[11:0] : 12'd0;
      q_rw <= (we[6] && ca[4:2] == 3'b100 && ca[1:0] == 3) ? cw[11:0] : 12'd0;
    end

  // ---------------- read-back words (0x920-0x927) ----------------
  // 0 control status, 1 TIA status, 2 pool, 3 GPIO raw pads + codec events, 4 timer captures + timer
  // events, 5 matcher events, linear events, FSM, 6-7 SerDes words
  reg [63:0] t_stat;
  always @(posedge clk or negedge rst_n_s)
    if (!rst_n_s) t_stat <= 0;
    else t_stat <= {f_cmd, 2'd0, t_ovf, t_busy, t_ready, t_fire, t_state};
  assign rd_words = {
    {s_rx[3], s_rx[2]},                                                                    // 7
    {s_rx[1], s_rx[0]},                                                                    // 6
    {21'd0, f_so, f_ev, 12'd0, pm_ev, ln_ev, pm_cb, pm_cm, g_so,
     r_ev[3], r_ev[2], r_ev[1], r_ev[0]},                                                  // 5
    {12'd0, s_ev[3], s_ev[2], s_ev[1], s_ev[0], t_ev[5], t_ev[4], t_ev[3], t_ev[2], t_ev[1], t_ev[0],
     t_cap[1], t_cap[0]},                                                                  // 4
    {45'd0, c_ev, p_rb},                                                                   // 3
    {16'd0, q_drop, q_pr, q_full, q_empty},                                                        // 2
    t_stat,                                                                                // 1
    {32'd0, c_status}};                                                                    // 0

  // ---------------- pin outputs: pin set / clear (cmd option a), then the pin layer ----------------
  pin_setclr #(.NP(15), .LATCH(L2)) u_psc (.clk(clk), .rst_n(rst_n_s), .cfg_we(we[7] && ca11[2:0] == 3'd7),
    .cfg_wdata(cw), .set(f_cmd[14:0]), .clr(f_cmd[29:15]), .val(xo[14:0]), .out(p_val));
  // OE: uio[7:4] from columns 15-18; uio[3:0] share them (codec tx_en / bidir mode 2)
  assign p_oe = {xo[18:15], xo[18:15]};
  wire _unused = &{ena, irq, miso_oe, t_setctx, t_ctxv, t_cpush[5:2], t_clost[5:2], t_act_a, t_act_b, f_cmd[30], pm_tag[0], pm_tag[1], pm_tag[2], 1'b0};
endmodule
