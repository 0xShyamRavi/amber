// Tier 1 frozen TIA: rule engine (tia_engine, L48 S4 W6 K1, G = 80 with 16
// global tag-match units, 16 pre-selected) + action unit (tia_act, 8-bit registers) + event
// capture (tia_events MODE 2, 64 positions with latched/level mode bits, global overflow).
// Wiring: event levels drive the 64 plain global positions; the engine's same-cycle consume
// (consume_c) clears them at the edge that registers the fire (the registered consume would
// clear one clock late and the rule would fire twice);
// action B event-clear targets 0..31 clear event positions 0..31 (target is 5 bits, so
// positions 32..63 can only be consumed; see the T2 report). Event mode word at cfg 0x500.
module tia_top #(
  parameter SLOTS = 4,
  parameter WIN   = 6,
  parameter USE_ACT = 1,     // debug/area split: 0 = registers and flags from inputs
  parameter USE_EV  = 1,     // debug/area split: 0 = event levels straight from ev_in
  parameter CFGL    = 1,     // config storage: 1 latches gated ~clk & en, 2 registered enable (T2b)
  parameter NPSV    = 0,     // per-slot pre-select depth, 8 bits per slot (0: 16 for all)
  parameter KEEPH   = 0,     // 1: keep the engine as its own hierarchy level in synthesis
  parameter ICG     = 0      // 1: window latch gates are library ICG cells (D1, )
) (
  input                     clk, rst_n, start,
  input  [SLOTS-1:0]        halt_req,
  input  [SLOTS-1:0]        stall,        // from the fabric: the slot's push still waits
  output [SLOTS-1:0]        halt_ack,
  input                     cfg_we,
  input  [11:0]             cfg_addr,
  input  [63:0]             cfg_wdata,
  input  [63:0]             ev_in,        // operator event pulses / status levels
  input  [63:0]             ftag,         // FIFO head tags (16 x 4)
  input  [15:0]             fne,          // FIFO not empty
  input  [63:0]             ext,          // external ALU sources (8 x 8)
  input  [143:0]            heads,        // FIFO head entries (12 x {tag, data}), from the pool
  input                     ovf_clr,
  input  [3:0]              rewind,       // FIFOs 0-3 are rewound in this clock
  output [11:0]             ha_mode,      // event positions 35-46 are latched: head-arrival events
  output [SLOTS*20-1:0]     act_a,
  output [SLOTS*8-1:0]      act_b,
  output [SLOTS-1:0]        fire_valid,
  output [SLOTS*5-1:0]      cur_state,
  output [SLOTS-1:0]        ready,
  output                    busy,
  output [SLOTS*8-1:0]      push_data,
  output [SLOTS*4-1:0]      push_tag,
  output [SLOTS*16-1:0]     txn,          // per slot {rewind, release, drop, commit} for FIFOs 0-3
  output [SLOTS*32-1:0]     pop, push, cmd,
  output [SLOTS-1:0]        setctx,
  output [SLOTS*5-1:0]      ctxv,
  output                    ev_ovf
);
  localparam IW = $clog2(WIN);
  wire [63:0]          ev_q;
  wire [79:0]          consume, consume_c;
  wire [SLOTS*64-1:0]  regs;
  wire [SLOTS*8-1:0]   flags;
  wire [SLOTS*32-1:0]  evclr_s;
  wire [SLOTS*IW-1:0]  win_idx;
  wire [63:0]          ovf;

  // KEEPH = 1 keeps the engine as its own module in synthesis (the integrated-vs-sum check)
  generate if (KEEPH) begin : g_kh
  (* keep_hierarchy *)
  tia_engine #(.SLOTS(SLOTS), .WIN(WIN), .LAYOUT(48), .G(80), .CMP_MODE(4), .K(1),
                  .STORE(1), .CPRE(1), .GTM(16), .GE(64), .NPS(16), .NPSV(NPSV), .CFGL(CFGL), .ICG(ICG)) u_eng (
    .clk(clk), .rst_n(rst_n), .start(start), .halt_req(halt_req), .stall(stall), .halt_ack(halt_ack),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata),
    .gsig({16'd0, ev_q}), .regs(regs), .flags(flags), .ftag(ftag), .fne(fne),
    .fire_valid(fire_valid), .win_idx(win_idx), .act_a(act_a), .act_b(act_b),
    .consume(consume), .consume_c(consume_c), .cur_state(cur_state), .ready(ready), .busy(busy));
  end else begin : g_fl
  tia_engine #(.SLOTS(SLOTS), .WIN(WIN), .LAYOUT(48), .G(80), .CMP_MODE(4), .K(1),
                  .STORE(1), .CPRE(1), .GTM(16), .GE(64), .NPS(16), .NPSV(NPSV), .CFGL(CFGL), .ICG(ICG)) u_eng (
    .clk(clk), .rst_n(rst_n), .start(start), .halt_req(halt_req), .stall(stall), .halt_ack(halt_ack),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata),
    .gsig({16'd0, ev_q}), .regs(regs), .flags(flags), .ftag(ftag), .fne(fne),
    .fire_valid(fire_valid), .win_idx(win_idx), .act_a(act_a), .act_b(act_b),
    .consume(consume), .consume_c(consume_c), .cur_state(cur_state), .ready(ready), .busy(busy));
  end endgenerate

  generate if (USE_ACT) begin : g_act
  tia_act #(.SLOTS(SLOTS), .W(8)) u_act (
    .clk(clk), .rst_n(rst_n), .fire(fire_valid), .act_a(act_a), .act_b(act_b), .ext(ext),
    .heads(heads), .push_tag(push_tag), .txn(txn), .regs(regs), .flags(flags), .push_data(push_data), .pop(pop), .push(push), .cmd(cmd),
    .evclr(evclr_s), .setctx(setctx), .ctxv(ctxv));
  end else begin : g_noact
    assign regs = {SLOTS{ext}}; assign flags = ext[SLOTS*8-1:0]; assign evclr_s = 0;
    assign push_data = 0; assign push_tag = 0; assign txn = 0; assign pop = 0; assign push = 0; assign cmd = 0; assign setctx = 0;
    assign ctxv = 0;
  end endgenerate

  reg [31:0] evclr;
  integer s;
  always @* begin
    evclr = 32'd0;
    for (s = 0; s < SLOTS; s = s + 1) evclr = evclr | evclr_s[s*32 +: 32];
  end

  // A start forgets every latched event and the overflow flag. Head-arrival events (positions 35 + F) also
  // forget one that arrives in that clock, on a start (the fabric reports the current heads afresh) and on
  // a rewind of F (the old head is gone).
  localparam HA = 35;
  wire [63:0] ev_mode;
  wire [63:0] stale = {{(64 - HA - 12){1'b0}}, {12{start}} | {8'd0, rewind}, {HA{1'b0}}};
  assign ha_mode = ev_mode[HA +: 12];
  generate if (USE_EV) begin : g_ev
  tia_events #(.NEV(64), .MODE(2), .CFGL(CFGL)) u_ev (
    .clk(clk), .rst_n(rst_n), .ev_in(ev_in), .consume(consume_c[63:0]), .evclr({32'd0, evclr} | {64{start}} | stale),
    .kill(stale), .mode(ev_mode), .ovf_clr(ovf_clr | start), .cfg_we(cfg_we && cfg_addr == 12'h500), .cfg_wdata(cfg_wdata),
    .ev_q(ev_q), .ovf(ovf));
  end else begin : g_noev
    assign ev_mode = 64'd0; assign ev_q = ev_in; assign ovf = {63'd0, ^consume_c};
  end endgenerate
  assign ev_ovf = ovf[0];
endmodule
