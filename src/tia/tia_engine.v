// tia_engine: the triggered-instruction rule engine: rule window, evaluation, reload and priority.
//
//
// How it works:
//  1. Early evaluation: window entry w may fire as soon as entries 0..w are loaded (they load
//     in window order), instead of waiting for the whole reload. If a slot fires a state change
//     while its own reload is still running, the rest of that reload is aborted.
//  2. Reload grant by a 2-bit per-slot priority (highest first, round-robin within equal
//     priority), non-preemptive: a running reload always finishes.
//  3. Consume precompute: the consumed global index of each condition (pre-select of its sel)
//     is computed from static storage, so only the winner mux and the 1-of-G decode remain
//     behind the evaluation. CPRE=1 (default): looked up once per rule at reload time (one
//     shared lookup at the staging register) and stored with the window entry (NC x 7 bits);
//     a slot must reload after its pre-select changes (halt + start). CPRE=0: every window
//     entry has its own lookup (no extra storage, ~4x the area).
//  4. Condition list: loc[0] = TRUE, 1-8 f0-f7, 9-12 r0-r3 == 0, 13 r0 == 1, 14-15 compare
//     units 0-1, 16-31 pre-selected globals. CMP_MODE 0: only TRUE and the globals.
//  5. Compare units are always pipelined (result registered, one cycle late).
//  6. Window write timing: SRAM DOUT is captured in a staging register, and the window latch
//     is transparent during the HIGH phase of the next cycle, its enable held by a low-phase
//     latch (the structure of a latch clock gate). Window paths start at a rising edge and get
//     a full cycle, so they are timed normally: needed because with early evaluation a slot
//     evaluates while its later entries are being written. Only the pre-select, compare-unit
//     and priority latches (written under halt) are false paths.
//  7. Tag-match pre-select entries: pre-select entries 0..TAGM-1 of
//     each slot have a 5-bit config word {value4, en} at 0x400 + 16*slot + j. en = 0: plain
//     global signal gsig[psel]. en = 1: fne[x] && ftag[x] == value, x = psel[3:0] (one of NF =
//     16 FIFO heads, 4-bit tags). Written under the slot's halt (false path, like u_ps).
//  8. Alternative: GTM global tag-match units shared by all slots. Unit u has a 9-bit config word
//     {value4, fifo4, en} at 0x480 + u; when enabled it replaces global signal gsig[G-GTM+u]
//     with fne[fifo] && ftag[fifo] == value, so slots reach it through the normal pre-select.
//     G > GE: positions GE.. are dedicated to the units (no
//     gsig fallback). Tag-match signals are levels: consume is generated only for positions
//     below GE (the assembler rejects a consume on a level signal).
//  9. NPS = 16 (default) or 32 pre-selected globals per slot. With 32 the
//     local list is 48 and sel is 6 bits: the extra (top) sel bit of condition j is borrowed
//     from act_b bit j, so the layout is unchanged (area/timing reference only). Pre-select
//     word j of slot s at 0x200 + NPS*s + j.
//
// Rule word, compare-unit word, index entry and config map (see tia_top.v and config/amber_cfg.v), plus
//   0x380 + slot: reload priority (2 bits, 3 = highest).
// Rule SRAM words are written only under global halt (all slots halted, busy = 0).
//
// Reload timing: grant cycle = index read; next cycle = first rule read; one read per cycle;
// rule i is on DOUT in the cycle after its read, staged at the next edge, and usable by the
// evaluation from that edge (in the latch's transparent phase). So entry 0 can fire 3 cycles
// after the grant, and the whole window is resident 2 + count edges after the state change
// if the port was free (as in A3). A pass-through state (handling rule at window position 0)
// costs 4 clocks per hop: grant/index read, rule read, DOUT -> stage, evaluate + fire.
module tia_engine (clk, rst_n, start, halt_req, stall, halt_ack, cfg_we, cfg_addr, cfg_wdata,
                      gsig, regs, flags, ftag, fne,
                      fire_valid, win_idx, act_a, act_b, consume, consume_c, cur_state, ready,
                      busy);
  parameter SLOTS    = 4;
  parameter WIN      = 6;
  parameter LAYOUT   = 48;   // 48 or 64
  parameter G        = 64;
  parameter CMP_MODE = 4;
  parameter K        = 2;
  parameter STORE    = 1;    // window/config storage: 0 flops, 1 latches
  parameter CPRE     = 1;    // consume precompute: 1 at reload time, 0 per window entry
  parameter TAGM     = 0;    // pre-select entries with tag match (0, 8 or 16)
  parameter GTM      = 0;    // global tag-match units (replace the top GTM global signals)
  parameter GE       = 64;   // consumable (event / plain) positions; G > GE: dedicated units
  parameter NPS      = 16;   // pre-selected globals per slot (16 or 32)
  parameter NPSV     = 0;    // per-slot pre-select depth, 8 bits per slot (0: NPS for every slot)
  parameter CFGL     = 1;    // config storage style when STORE = 1 (tia_store LATCH: 1 ~clk & en, 2 registered enable)
  parameter ICG      = 0;    // window latch gates: 0 and2(clk, low-phase enable latch), 1 library ICG (sg13cmos5l_lgcp_1)
  localparam NF      = 16;   // FIFO heads visible to tag match

  localparam RW     = LAYOUT;
  localparam NC     = (LAYOUT == 64) ? 3 : 2;
  localparam BW     = (LAYOUT == 64) ? 11 : 8;
  localparam O_NS   = RW - 6;
  localparam O_CONS = RW - 6 - 6 * NC - NC;
  localparam O_ACTA = O_CONS - 20;
  localparam O_ACTB = (LAYOUT == 64) ? 6 : 0;
  localparam KE     = (CMP_MODE == 4) ? K : 0;
  localparam PSW    = $clog2(G);
  localparam BKW    = (SLOTS > 1) ? $clog2(SLOTS) : 1;
  localparam IW     = $clog2(WIN);
  localparam CNT_W  = 4;
  localparam EPW    = (LAYOUT == 64) ? 4 : 3;
  localparam IBASE  = (LAYOUT == 64) ? 192 : 170;
  localparam EW     = BKW + 5;
  localparam CSW    = 1 + PSW;                           // consumed: valid + global index
  localparam SW     = (NPS > 16) ? 6 : 5;                // condition select width
  localparam NL     = 16 + NPS;                          // local list length
  localparam PL_W   = NC * CSW + 20 + BW + 5;            // consumed x NC, actA, actB, ns

  input                      clk, rst_n, start;
  input      [SLOTS-1:0]     halt_req;
  input      [SLOTS-1:0]     stall;        // the slot's push still waits: no fire, no halt ack
  output reg [SLOTS-1:0]     halt_ack;
  input                      cfg_we;
  input      [11:0]          cfg_addr;
  input      [63:0]          cfg_wdata;
  input      [G-1:0]         gsig;
  input      [SLOTS*64-1:0]  regs;
  input      [SLOTS*8-1:0]   flags;
  input      [NF*4-1:0]      ftag;       // FIFO head tags
  input      [NF-1:0]        fne;        // FIFO not empty
  output reg [SLOTS-1:0]     fire_valid;
  output reg [SLOTS*IW-1:0]  win_idx;
  output reg [SLOTS*20-1:0]  act_a;
  output reg [SLOTS*BW-1:0]  act_b;
  output reg [G-1:0]         consume;
  output     [G-1:0]         consume_c;  // same-cycle consume (clears event latches at the
                                         // edge that registers the fire: no double fire)
  output reg [SLOTS*5-1:0]   cur_state;
  output reg [SLOTS-1:0]     ready;      // whole window resident (status)
  output                     busy;

  genvar s, w, j, k;
  integer a, b;

  // ---------------- SRAM port and reload FSM ----------------
  wire cfg_rule = cfg_we && cfg_addr[11:8] == 4'h0;

  reg              ph_idx;
  reg  [BKW-1:0]   aslot;
  reg  [1:0]       aoff;
  reg  [7:0]       raddr;
  reg  [CNT_W-1:0] rleft;
  reg  [CNT_W-1:0] wptr;
  reg  [BKW-1:0]   rslot;
  reg              rd_v, rd_last;
  reg  [BKW-1:0]   rd_slot;
  reg  [CNT_W-1:0] rd_ptr;

  wire [RW-1:0]    r_rdata;
  wire [63:0]      iword  = {{(64-RW){1'b0}}, r_rdata};
  wire [15:0]      ient   = iword[aoff*16 +: 16];
  wire [7:0]       istart = ient[7:0];
  wire [CNT_W-1:0] icount = ient[11:8];

  // state changes this cycle (also used to abort a slot's own reload)
  wire [SLOTS-1:0] sc;

  // priority grant: highest priority among pending, round-robin within it
  reg  [SLOTS-1:0] pend;
  reg  [BKW-1:0]   rr, gslot;
  reg              any_pend;
  reg  [1:0]       pmax;
  wire [SLOTS*2-1:0] prio;
  integer cand;
  always @* begin
    pmax = 2'd0;
    for (a = 0; a < SLOTS; a = a + 1)
      if (pend[a] && prio[a*2 +: 2] > pmax) pmax = prio[a*2 +: 2];
    any_pend = 1'b0; gslot = rr;
    for (a = SLOTS - 1; a >= 0; a = a - 1) begin
      cand = (rr + a) % SLOTS;
      if (pend[cand] && prio[cand*2 +: 2] == pmax) begin any_pend = 1'b1; gslot = cand; end
    end
  end
  wire abort_r      = rleft != 0 && sc[rslot];     // slot whose rules are being read moved on
  wire rd_issue_idx = ph_idx && icount != 0 && !cfg_rule && !sc[aslot];
  wire rd_issue     = !ph_idx && rleft != 0 && !cfg_rule && !abort_r;
  // Port free this cycle. A cycle freed by an abort stays idle, so the aborting slot (pending
  // from the next edge) competes on priority in the next cycle instead of losing the port to
  // a whole foreign reload on every hop of a pass-through chain.
  wire gnt_ok       = !ph_idx && rleft == 0 && !cfg_rule;
  wire gnt_v        = any_pend && gnt_ok;
  wire [EW-1:0] gent  = {gslot, cur_state[gslot*5 +: 5]};
  wire [7:0]    gword = IBASE + gent / EPW;
  wire [1:0]    goff  = gent % EPW;

  wire          r_re   = gnt_v || rd_issue_idx || rd_issue;
  wire [7:0]    r_addr = cfg_rule ? cfg_addr[7:0] : gnt_v ? gword : ph_idx ? istart : raddr;
  tia_rule_mem #(.RW(RW), .IDX_SEP(0)) u_mem (
    .clk(clk), .r_re(r_re && !cfg_rule), .r_we(cfg_rule), .r_addr(r_addr),
    .r_wdata(cfg_wdata[RW-1:0]), .r_rdata(r_rdata),
    .i_re(1'b0), .i_we(1'b0), .i_addr(8'd0), .i_wdata(16'd0), .i_rdata());
  assign busy = ph_idx | (rleft != 0);

  // ---------------- window write staging ----------------
  // stage: DOUT captured at the edge after its read data appears (rd_v cycle)
  reg  [RW-1:0]    stg;
  always @(posedge clk) if (rd_v) stg <= r_rdata;
  // reload-time consume lookup (CPRE=1): consumed {valid, global index} per condition of the
  // rule on DOUT, from the pre-select of the slot being reloaded
  wire [SLOTS*NPS*PSW-1:0] psel_all;
  wire [NC*CSW-1:0]       dout_c;
  reg  [NC*CSW-1:0]       stgc;
  generate
    for (j = 0; j < NC; j = j + 1) begin : g_dc
      wire [SW-1:0] dsel;
      if (NPS > 16) begin : g_d6
        assign dsel = {r_rdata[O_ACTB + j], r_rdata[RW - 7 - 6 * j -: 5]};
      end else begin : g_d5
        assign dsel = r_rdata[RW - 7 - 6 * j -: 5];
      end
      wire [SW-1:0] dgx = dsel - 16;
      wire [$clog2(NPS)-1:0] dgi = dgx[$clog2(NPS)-1:0];   // index within this slot's list
      assign dout_c[j*CSW +: CSW] = {r_rdata[O_CONS + j] & (dsel >= 16),
                                     psel_all[(rd_slot * NPS + dgi) * PSW +: PSW]};
    end
    if (CPRE && STORE) begin : g_stgc
      always @(posedge clk) if (rd_v) stgc <= dout_c;
    end
  endgenerate
  // write enable for the next cycle, held through its high phase by a low-phase latch
  wire [SLOTS*WIN-1:0] wen_d;
  generate
    for (s = 0; s < SLOTS; s = s + 1) begin : g_wd
      for (w = 0; w < WIN; w = w + 1) begin : g_w
        assign wen_d[s*WIN + w] = rd_v && rd_slot == s && rd_ptr == w;
      end
    end
  endgenerate

  // ---------------- per-slot window, condition list, evaluation ----------------
  wire [SLOTS-1:0]      w_any;
  wire [SLOTS*IW-1:0]   w_idx;
  wire [SLOTS*PL_W-1:0] w_pl;
  reg  [SLOTS*WIN-1:0]  loaded;

  // global signals as seen by the pre-select (top GTM replaced by tag-match units)
  wire [G-1:0] gsx;
  generate
    for (j = 0; j < G; j = j + 1) begin : g_gtm
      if (j >= G - GTM) begin : g_u
        wire [8:0] tc;
        tia_store #(.W(9), .LATCH(STORE ? CFGL : 0)) u_tm (
          .clk(clk), .en(cfg_we && cfg_addr == 12'h480 + j - (G - GTM)),
          .d(cfg_wdata[8:0]), .q(tc));
        wire [3:0] fx = tc[4:1];
        wire hit = fne[fx] && ftag[fx*4 +: 4] == tc[8:5];
        if (j >= GE) begin : g_ded
          assign gsx[j] = tc[0] & hit;
        end else begin : g_shr
          assign gsx[j] = tc[0] ? hit : gsig[j];
        end
      end else begin : g_p
        assign gsx[j] = gsig[j];
      end
    end
  endgenerate

  generate
    for (s = 0; s < SLOTS; s = s + 1) begin : g_slot
      tia_store #(.W(2), .LATCH(STORE ? CFGL : 0)) u_pr (
        .clk(clk), .en(cfg_we && cfg_addr == 12'h380 + s), .d(cfg_wdata[1:0]),
        .q(prio[s*2 +: 2]));
      wire [NPS*PSW-1:0] psel;
      wire [NPS-1:0]     gsel;
      localparam NPS_S = NPSV ? ((NPSV >> (8 * s)) & 255) : NPS;
      for (j = 0; j < NPS; j = j + 1) begin : g_ps
       if (j >= NPS_S) begin : g_none           // shallower slot: entry absent, reads as false
        assign psel[j*PSW +: PSW] = {PSW{1'b0}};
        assign gsel[j] = 1'b0;
       end else begin : g_on
        tia_store #(.W(PSW), .LATCH(STORE ? CFGL : 0)) u_ps (
          .clk(clk), .en(cfg_we && cfg_addr == 12'h200 + NPS * s + j),
          .d(cfg_wdata[PSW-1:0]), .q(psel[j*PSW +: PSW]));
        if (j < TAGM) begin : g_tm
          wire [4:0] tm;
          tia_store #(.W(5), .LATCH(STORE ? CFGL : 0)) u_tm (
            .clk(clk), .en(cfg_we && cfg_addr == 12'h400 + 16 * s + j),
            .d(cfg_wdata[4:0]), .q(tm));
          wire [3:0] fx = psel[j*PSW +: 4];
          assign gsel[j] = tm[0] ? (fne[fx] && ftag[fx*4 +: 4] == tm[4:1])
                                 : gsx[psel[j*PSW +: PSW]];
        end else begin : g_pl
          assign gsel[j] = gsx[psel[j*PSW +: PSW]];
        end
       end
      end
      assign psel_all[s*NPS*PSW +: NPS*PSW] = psel;
      wire [63:0] r = regs[s*64 +: 64];
      wire [1:0]  cu;
      for (k = 0; k < 2; k = k + 1) begin : g_cu
        if (k < KE) begin : g_on
          wire [21:0] c;
          wire        res;
          reg         q;
          tia_store #(.W(22), .LATCH(STORE ? CFGL : 0)) u_cfg (
            .clk(clk), .en(cfg_we && cfg_addr == 12'h300 + 2 * s + k),
            .d(cfg_wdata[21:0]), .q(c));
          tia_regcmp #(.SLOTS(1), .W(8)) u_cmp (
            .regs(r), .bank(1'b0), .lidx(c[2:0]), .mask(c[19:12]), .op(c[21:20]),
            .imm(c[11:4]), .rhs_is_reg(c[3]), .ridx(c[6:4]), .r(res));
          always @(posedge clk) q <= res;
          assign cu[k] = q;
        end else begin : g_off
          assign cu[k] = 1'b0;
        end
      end
      wire [15:0] lsig;
      if (CMP_MODE == 4) begin : g_loc4
        assign lsig = {cu, r[0 +: 8] == 8'd1,
                       r[24 +: 8] == 8'd0, r[16 +: 8] == 8'd0, r[8 +: 8] == 8'd0, r[0 +: 8] == 8'd0,
                       flags[s*8 +: 8], 1'b1};
      end else begin : g_loc0
        assign lsig = 16'd1;
      end
      wire [NL-1:0] loc = {gsel, lsig};

      wire [WIN-1:0]      g;
      wire [WIN*PL_W-1:0] pl;
      wire [WIN-1:0]      ld = loaded[s*WIN +: WIN];
      for (w = 0; w < WIN; w = w + 1) begin : g_rule
        wire [RW-1:0]     q;
        wire [NC*CSW-1:0] qc;     // stored consume lookup (CPRE=1)
        if (STORE) begin : g_lat
          // enable held by a low-phase latch; window latch transparent while clk is high
          wire gate;
          if (ICG) begin : g_icg
            // the same structure as one library cell: CTS sees a clock-gating cell and balances through it
            sg13cmos5l_lgcp_1 u_icg (.GCLK(gate), .CLK(clk), .GATE(wen_d[s*WIN + w]));
          end else begin : g_and
            reg en_l;
            /* verilator lint_off LATCH */  // intentional latch
            always @* if (~clk) en_l = wen_d[s*WIN + w];
            /* verilator lint_on LATCH */
            assign gate = clk & en_l;
          end
          (* keep *) reg [RW-1:0] m;
          /* verilator lint_off LATCH */  // intentional latch
          always @* if (gate) m = stg;
          /* verilator lint_on LATCH */
          assign q = m;
          if (CPRE) begin : g_c1
            (* keep *) reg [NC*CSW-1:0] mc;
            /* verilator lint_off LATCH */  // intentional latch
            always @* if (gate) mc = stgc;
            /* verilator lint_on LATCH */
            assign qc = mc;
          end
        end else begin : g_ff
          (* keep *) reg [RW-1:0] m;
          always @(posedge clk) if (rd_v && rd_slot == s && rd_ptr == w) m <= r_rdata;
          assign q = m;
          if (CPRE) begin : g_c1
            (* keep *) reg [NC*CSW-1:0] mc;
            always @(posedge clk) if (rd_v && rd_slot == s && rd_ptr == w) mc <= dout_c;
            assign qc = mc;
          end
        end
        wire [NC-1:0] c;
        for (j = 0; j < NC; j = j + 1) begin : g_c
          wire [SW-1:0] sel;
          if (NPS > 16) begin : g_s6
            assign sel = {q[O_ACTB + j], q[RW - 7 - 6 * j -: 5]};
          end else begin : g_s5
            assign sel = q[RW - 7 - 6 * j -: 5];
          end
          wire       pol = q[RW - 12 - 6 * j];
          wire [SW-1:0] gx = sel - 16;
          wire [$clog2(NPS)-1:0] gi = gx[$clog2(NPS)-1:0];
          assign c[j] = loc[sel] ^ pol;
          // consumed global index, from static storage
          if (CPRE) begin : g_cs1
            assign pl[w*PL_W + j*CSW +: CSW] = qc[j*CSW +: CSW];
          end else begin : g_cs0
            assign pl[w*PL_W + j*CSW +: CSW] = {q[O_CONS + j] & (sel >= 16), psel[gi*PSW +: PSW]};
          end
        end
        assign g[w] = (&ld[w:0]) & q[RW-1] & (&c);
        assign pl[w*PL_W + NC*CSW +: PL_W - NC*CSW] =
          {q[O_NS +: 5], q[O_ACTB +: BW], q[O_ACTA +: 20]};
      end
      wire [WIN-1:0] gnt;
      tia_prio #(.N(WIN)) u_prio (.req(g & {WIN{~(halt_req[s] | stall[s])}}), .gnt(gnt),
                                  .idx(w_idx[s*IW +: IW]), .any(w_any[s]));
      tia_onehot_mux #(.N(WIN), .W(PL_W)) u_mux (.sel(gnt), .d(pl), .o(w_pl[s*PL_W +: PL_W]));
      assign sc[s] = w_any[s] && w_pl[s*PL_W + NC*CSW + 20 + BW +: 5] != cur_state[s*5 +: 5];
    end
  endgenerate

  reg [G-1:0] cons_c;
  always @* begin
    cons_c = {G{1'b0}};
    for (a = 0; a < SLOTS; a = a + 1)
      for (b = 0; b < NC; b = b + 1)
        if (w_any[a] && w_pl[a*PL_W + b*CSW + PSW])
          cons_c = cons_c | ({{(G-1){1'b0}}, 1'b1} << w_pl[a*PL_W + b*CSW +: PSW]);
    if (G > GE) cons_c = cons_c & {{(G-GE){1'b0}}, {GE{1'b1}}};   // levels are not consumed
  end

  assign consume_c = cons_c;

  // ---------------- state, reload control, registered outputs ----------------
  localparam P_ACT = NC * CSW;
  localparam P_NS  = PL_W - 5;
  always @(posedge clk or negedge rst_n) begin : g_seq
    integer sa, sb;   // local loop variables (module-level a/b are also used in comb blocks)
    if (!rst_n) begin
      fire_valid <= 0; win_idx <= 0; act_a <= 0; act_b <= 0; consume <= 0;
      cur_state <= 0; ready <= 0; pend <= 0; rr <= 0; halt_ack <= 0; loaded <= 0;
      ph_idx <= 0; aslot <= 0; aoff <= 0; raddr <= 0; rleft <= 0; wptr <= 0; rslot <= 0;
      rd_v <= 0; rd_last <= 0; rd_slot <= 0; rd_ptr <= 0;
    end else begin
      fire_valid <= w_any; win_idx <= w_idx; consume <= cons_c;
      // reload pipeline
      rd_v <= rd_issue_idx || rd_issue;
      if (rd_issue_idx) begin
        raddr <= istart + 1'b1; rleft <= icount - 1'b1; wptr <= 1; rslot <= aslot;
        rd_slot <= aslot; rd_ptr <= 0; rd_last <= (icount == 1);
      end else if (rd_issue) begin
        raddr <= raddr + 1'b1; rleft <= rleft - 1'b1; wptr <= wptr + 1'b1;
        rd_slot <= rslot; rd_ptr <= wptr; rd_last <= (rleft == 1);
      end else if (abort_r) begin
        rleft <= 0;
      end
      if (rd_v) begin
        if (rd_ptr < WIN) loaded[rd_slot*WIN + rd_ptr] <= 1'b1;
        if (rd_last) ready[rd_slot] <= 1'b1;
      end
      if (ph_idx && icount == 0) ready[aslot] <= 1'b1;
      ph_idx <= gnt_v;
      if (gnt_v) begin
        aslot <= gslot; aoff <= goff;
        pend[gslot] <= 1'b0;
        rr <= (gslot + 1) % SLOTS;
        for (sb = 0; sb < WIN; sb = sb + 1) loaded[gslot*WIN + sb] <= 1'b0;
      end
      // outputs and state changes last: a state change wins over a same-edge reload write
      for (sa = 0; sa < SLOTS; sa = sa + 1) begin
        act_a[sa*20 +: 20] <= w_pl[sa*PL_W + P_ACT +: 20];
        act_b[sa*BW +: BW] <= w_pl[sa*PL_W + P_ACT + 20 +: BW];
        halt_ack[sa] <= halt_req[sa] && !stall[sa] && !(rd_v && rd_slot == sa) && !(ph_idx && aslot == sa);
        if (sc[sa]) begin
          cur_state[sa*5 +: 5] <= w_pl[sa*PL_W + P_NS +: 5];
          ready[sa] <= 1'b0;
          pend[sa]  <= 1'b1;
          for (sb = 0; sb < WIN; sb = sb + 1) loaded[sa*WIN + sb] <= 1'b0;
        end
      end
      if (start) begin
        pend  <= {SLOTS{1'b1}};
        ready <= 0;
        loaded <= 0;
      end
    end
  end
endmodule
