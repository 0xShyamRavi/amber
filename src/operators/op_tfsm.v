// M4 table FSM
// 64 entries of {ev, dsel, out[OW], ns[4:0]} (written at tbl_addr, latches). geo: 0 = 8 states x
// 8 codes (index {s[2:0], code[2:0]}), 1 = 16 x 4 ({s[3:0], code[1:0]}), 2 = 32 x 2 ({s, code[0]}).
// The entry at {state, code} holds until its dwell source fires: dsel 0 = every clock, else
// dwell strobe sin[3 + dsel - 1]. Then state <= ns, out <= out, ev pulses if set.
// FULL = 0: 8 x 8 fixed, no dwell (steps on every clock), entries {ev, out, ns[2:0]}.
module op_tfsm #(
  parameter OW = 4,
  parameter NDS = 4,             // dwell select width: NDS values (0 = every clock, 1..NDS-1 = strobes)
  parameter FULL = 1,
  parameter IXDUP = 4,           // copies of the table index logic (4: per quarter, 1: single)
  parameter LATCH = 1
) (
  input              clk, rst_n,
  input              cfg_we,
  input  [1:0]       cfg_addr,   // 0: geo word
  input  [15:0]      cfg_wdata,
  input              tbl_we,
  input  [5:0]       tbl_addr,
  input  [15:0]      tbl_wdata,
  input  [2+NDS-1:0] sin,        // {dwell strobes [NDS-2:0], code[2:0]}
  output [OW-1:0]    sout,
  output             ev
);
  localparam DW = $clog2(NDS);
  localparam SW = FULL ? 5 : 3;
  localparam EW = FULL ? SW + OW + DW + 1 : SW + OW + 1;
  wire [1:0] geo;
  generate
    if (FULL) begin : g_geo
      wire [1:0] gq;
      op_cfg #(.CW(2), .AW(2), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(gq));
      assign geo = gq;
    end else begin : g_nogeo
      assign geo = 2'd0;
    end
  endgenerate
  wire [64*EW-1:0] tbl;
  genvar e;
  generate
    for (e = 0; e < 64; e = e + 1) begin : g_e
      tia_store #(.W(EW), .LATCH(LATCH), .KEEP(0)) u_e (.clk(clk), .en(tbl_we && tbl_addr == e), .d(tbl_wdata[EW-1:0]),
                                               .q(tbl[e*EW +: EW]));
    end
  endgenerate
  reg [SW-1:0] s;
  reg [OW-1:0] o;
  reg evq;
  wire [2:0] code = sin[2:0];
  wire [5:0] ix = (geo == 0) ? {s[2:0], code} : (geo == 1) ? {s[3:0], code[1:0]} : {s[4:0], code[0]};
  // Table read. IXDUP = 4: two-level read (four 16:1 quarter muxes, then 4:1), each quarter with its
  // own copy of the index logic in a kept submodule, so no index net fans out to all 64 entries
  // (the single-copy index drove ~144 loads). IXDUP = 1: one 64:1 mux.
  wire [EW-1:0] ent;
  genvar qd;
  generate
    if (IXDUP == 4) begin : g_ix4
      wire [4*EW-1:0] qv;
      for (qd = 0; qd < 4; qd = qd + 1) begin : g_q
        wire [3:0] lo;
        (* keep_hierarchy *) op_tfsm_ix u_ix (.geo(geo), .s(s), .code(code), .lo(lo));
        wire [16*EW-1:0] qt = tbl[qd*16*EW +: 16*EW];
        assign qv[qd*EW +: EW] = qt[lo*EW +: EW];
      end
      assign ent = qv[ix[5:4]*EW +: EW];
    end else begin : g_ix1
      assign ent = tbl[ix*EW +: EW];
    end
  endgenerate
  wire [SW-1:0] ns = ent[SW-1:0];
  wire [OW-1:0] eo = ent[SW +: OW];
  wire eev = ent[EW-1];
  wire step;
  generate
    if (FULL) begin : g_dw
      wire [DW-1:0] ds = ent[SW + OW +: DW];
      wire [NDS-1:0] srcs = {sin[3 +: NDS-1], 1'b1};
      assign step = srcs[ds];
    end else begin : g_nodw
      assign step = 1'b1;
    end
  endgenerate
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin s <= 0; o <= 0; evq <= 0; end
    else if (cfg_we || tbl_we) begin s <= 0; o <= 0; evq <= 0; end     // a config write restarts the FSM
    else begin
      evq <= step & eev;
      if (step) begin s <= ns; o <= eo; end
    end
  assign sout = o;
  assign ev = evq;
endmodule
