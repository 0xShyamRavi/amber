// R5 v2: the TIA <-> operator fabric with the section-3 decisions.
//   item 1  C1 final: no setctx / context path (setctx dropped from the ISA)
//   item 5  configurable event select: NSEL positions of the event vector, each picking 1 of NSRC
//           GPIO-edge / codec events (config: word p at cfg_addr = p, cfg_wdata[4:0] = source)
//   item 6  only the event side and the pool side are registered (REG); the cmd lines are
//           combinational (the fabric sits next to the TIA)
// Command side (TIA outputs, per slot: one-hot pop / push / cmd strobes on 32 targets, push data):
//   pop  targets 0..NF-1 -> FIFO pool pop (OR over slots)
//   push targets 0..NF-1 -> FIFO pool push (OR over slots); entry = {push tag, push data}; with two
//                           slots pushing the same FIFO in one clock the lower slot wins
//   cmd  targets 0..31   -> 32 command lines (OR over slots)
//   txn  {rewind, release, drop, commit} x FIFOs 0-3 -> pool transaction strobes (OR over slots)
// Event side (inputs of the TIA):
//   ev_in[63:0]  = {pad, misc[NME], selected GPIO/codec events[NSEL], FIFO events[NF], operator events[NOE]}
//   FIFO positions (NOE + f): by the event mode bit, the not-empty level (0) or a one-clock pulse when a new
//   head lands (1); at a TIA start, a head that is already there is reported once more.
//   fne[15:0], ftag[63:0] = FIFO not-empty and head tags; ext[63:0] = 2 x 16-bit captures,
//   4 FIFO head bytes (the head bytes come straight from the pool, without the register)
module tia_fabric #(
  parameter SLOTS = 4,
  parameter NF    = 12,
  parameter NOE   = 35,
  parameter NSEL  = 16,
  parameter NSRC  = 32,
  parameter NME   = 1,
  parameter REG   = 1,      // register the event side and the pool side
  parameter REGCMD = 0,     // register the cmd lines too (v1 behaviour)
  parameter LATCH = 2       // event-select config storage
) (
  input                    clk, rst_n,
  input  [SLOTS*32-1:0]    t_pop, t_push, t_cmd,
  input  [SLOTS*8-1:0]     t_push_data,
  input  [SLOTS*4-1:0]     t_push_tag,
  input  [SLOTS*16-1:0]    t_txn,
  output [15:0]            f_txn,
  input  [NF-1:0]          push_gone, // the entry on f_push[f] is stored, dropped or discarded in this clock
  output [SLOTS-1:0]       stall,     // the slot fires no rule: its push is on the way or still waits
  output [NF-1:0]          push_lost, // a TIA entry is dropped: another slot's entry has the register
  output [NF-1:0]          f_push, f_pop,
  output [NF*12-1:0]       f_din,
  output [31:0]            cmd,
  input                    cfg_we,
  input  [3:0]             cfg_addr,
  input  [4:0]             cfg_wdata,
  input  [NOE-1:0]         op_ev,
  input  [NSRC-1:0]        gp_src,    // GPIO rise / fall and codec events
  input  [NME-1:0]         misc_ev,
  input  [NF-1:0]          f_empty,
  input  [NF-1:0]          f_land,    // a new head lands at the end of this clock
  input  [NF-1:0]          ha_mode,   // 1: position NOE + f carries head arrivals
  input                    start,     // TIA start pulse
  input  [NF*12-1:0]       f_dout,
  input  [31:0]            caps,
  output [63:0]            ev_in, ftag, ext,
  output [15:0]            fne
);
  // ---- command side
  reg [31:0] o_pop, o_push, o_cmd;
  reg [15:0] o_txn;
  reg [NF*12-1:0] din;
  integer s, f;
  always @* begin
    o_pop = 0; o_push = 0; o_cmd = 0; o_txn = 0; din = 0;
    for (s = SLOTS - 1; s >= 0; s = s - 1) begin
      o_pop  = o_pop  | t_pop [s*32 +: 32];
      o_push = o_push | t_push[s*32 +: 32];
      o_cmd  = o_cmd  | t_cmd [s*32 +: 32];
      o_txn  = o_txn  | t_txn [s*16 +: 16];
      for (f = 0; f < NF; f = f + 1)
        if (t_push[s*32 + f]) din[f*12 +: 12] = {t_push_tag[s*4 +: 4], t_push_data[s*8 +: 8]};
    end
  end
  // ---- push hold (REG = 1): the push register keeps an entry until push_gone. A slot that pushed waits:
  // in the clock of its action (from t_push), the clock after it, and as long as its entry is held.
  // A second entry for a held FIFO, or a higher slot's entry in the same clock, is dropped; its slot goes on.
  wire [NF-1:0]    hold = REG ? f_push & ~push_gone : {NF{1'b0}};
  wire [NF*12-1:0] din_h;
  reg  [NF-1:0]    lost;
  reg  [SLOTS-1:0] t_any, won, kept;       // slot pushes / wins its FIFO in this clock / gets the register
  reg  [SLOTS*4-1:0] fsel;                 // FIFO of the slot's push
  reg  [NF-1:0]    seen;
  integer sp, fp;
  always @* begin
    lost = 0; seen = 0; t_any = 0; won = 0; kept = 0; fsel = 0;
    for (sp = 0; sp < SLOTS; sp = sp + 1) begin
      t_any[sp] = |t_push[sp*32 +: NF];
      for (fp = 0; fp < NF; fp = fp + 1)
        if (t_push[sp*32 + fp]) begin
          fsel[sp*4 +: 4] = fsel[sp*4 +: 4] | fp[3:0];
          if (!seen[fp]) begin won[sp] = 1'b1; if (!hold[fp]) kept[sp] = 1'b1; end
          if (seen[fp] || hold[fp]) lost[fp] = 1'b1;
        end
      seen = seen | t_push[sp*32 +: NF];
    end
  end
  assign push_lost = lost;
  wire [15:0]      hold16 = {{(16 - NF){1'b0}}, hold};
  genvar k;
  generate
    for (k = 0; k < NF; k = k + 1) begin : g_h
      assign din_h[k*12 +: 12] = hold[k] ? f_din[k*12 +: 12] : din[k*12 +: 12];
    end
    for (k = 0; k < SLOTS; k = k + 1) begin : g_st
      reg       w1, own;
      reg [3:0] of;
      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin w1 <= 1'b0; own <= 1'b0; of <= 4'd0; end
        else begin
          w1  <= REG && won[k];
          own <= REG && (kept[k] || (own && hold16[of]));
          if (kept[k]) of <= fsel[k*4 +: 4];
        end
      assign stall[k] = REG && (t_any[k] || w1 || own);
    end
  endgenerate
  // ---- event select (item 5)
  wire [NSEL-1:0] gsel;
  generate
    for (k = 0; k < NSEL; k = k + 1) begin : g_sel
      wire [4:0] sel;
      tia_store #(.W(5), .LATCH(LATCH)) u_c (.clk(clk), .en(cfg_we && cfg_addr == k), .d(cfg_wdata), .q(sel));
      assign gsel[k] = gp_src[sel];
    end
  endgenerate
  // ---- event side
  localparam NEV = NOE + NF + NSEL + NME;
  wire [NF-1:0] fev = (ha_mode & (f_land | (~f_empty & {NF{start}}))) | (~ha_mode & ~f_empty);
  wire [63:0] ev_w = {{(64 - NEV){1'b0}}, misc_ev, gsel, fev, op_ev};
  wire [15:0] fne_w = {{(16 - NF){1'b0}}, ~f_empty};
  wire [63:0] ftag_w;
  generate
    for (k = 0; k < 16; k = k + 1) begin : g_t
      if (k < NF) begin : g_y
        assign ftag_w[4*k +: 4] = f_dout[k*12 + 8 +: 4];
      end else begin : g_n
        assign ftag_w[4*k +: 4] = 4'd0;
      end
    end
  endgenerate
  assign ext[31:0] = {f_dout[36 +: 8], f_dout[24 +: 8], f_dout[12 +: 8], f_dout[0 +: 8]};
  localparam NO = 16 + 2 * NF + NF * 12 + 64 + 16 + 64 + 32;
  wire [NO-1:0] w = {o_txn, o_pop[NF-1:0], o_push[NF-1:0] | hold, din_h, ev_w, fne_w, ftag_w, caps};
  wire [NO-1:0] q;
  generate
    if (REG) begin : g_r
      reg [NO-1:0] r;
      always @(posedge clk or negedge rst_n) if (!rst_n) r <= 0; else r <= w;
      assign q = r;
    end else begin : g_c
      assign q = w;
    end
    if (REGCMD) begin : g_rc
      reg [31:0] rc;
      always @(posedge clk or negedge rst_n) if (!rst_n) rc <= 0; else rc <= o_cmd;
      assign cmd = rc;
    end else begin : g_cc
      assign cmd = o_cmd;
    end
  endgenerate
  assign {f_txn, f_pop, f_push, f_din, ev_in, fne, ftag, ext[63:32]} = q;
endmodule
