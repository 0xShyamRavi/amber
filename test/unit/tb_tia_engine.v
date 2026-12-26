// Self-check + latency measurement for tia_engine with the PDK SRAM models (-DFUNCTIONAL).
//  functional: stay rule, halt/ack, consume (precomputed), state change + reload, compare unit,
//              r0==0 flag, early evaluation (first rule fires before the reload completes)
//  latency (A3b, ):
//   1 byte loop: event -> fire of a resident rule
//   2 chain: the last slot walks 5 pass-through states (handling rule at window position 0,
//     every state a full window) while every other slot starts a full-window reload in the
//     same cycle; event -> fire of the 5th state's rule, all priorities equal and with the
//     chain slot at the highest priority; and at highest priority when the others' reloads
//     started one cycle earlier (one foreign reload already granted, non-preemptive)
//   3 worst case: all slots reload a full window at once (whole window resident)
// Lines starting "LAT " are parsed by the report.
`timescale 1ns/1ps
module tb_tia_engine;
  parameter LAYOUT = 48;
  parameter STORE = 1;
  parameter CMP_MODE = 4;
  parameter K = 2;
  parameter WIN = 6;
  parameter SLOTS = 4;
  parameter CPRE = 1;
  parameter TAGM = 0;
  parameter GTM = 0;
  parameter G = 64;
  parameter NPS = 16;
  parameter NPSV = 0;
  parameter CFGL = 1;
  parameter ICG = 0;
  parameter GE = (G > 64) ? G - GTM : 64;
  localparam RW = LAYOUT, NC = (LAYOUT == 64) ? 3 : 2;
  localparam BW = (LAYOUT == 64) ? 11 : 8, IW = $clog2(WIN);
  localparam EPW = (LAYOUT == 64) ? 4 : 3, IBASE = (LAYOUT == 64) ? 192 : 170;
  localparam O_CONS = RW - 6 - 6 * NC - NC, O_ACTA = O_CONS - 20, O_ACTB = (LAYOUT == 64) ? 6 : 0;
  localparam CU0 = 14, Z0 = 9, CS = SLOTS - 1;   // CS: chain slot
  // loc 16 + j = gsig[j] (slot 1: j = 0 -> gsig[20])
  localparam E_STAY0 = 0, E_ST3 = 1, E_CUALT = 2, E_Z0 = 3, E_ALL = 10, E_CHAIN = 11, E_BYTE = 12;

  reg clk = 0, rst_n = 0, start = 0, cfg_we = 0;
  reg [SLOTS-1:0] halt_req = 0;
  reg [11:0] cfg_addr = 0;
  reg [63:0] cfg_wdata = 0;
  reg [G-1:0] gsig = 0;
  reg [SLOTS*64-1:0] regs = 0;
  reg [SLOTS*8-1:0] flags = 0;
  reg [63:0] ftag = 0;
  reg [15:0] fne = 0;
  wire [SLOTS-1:0] fire_valid, ready, halt_ack;
  wire [SLOTS*IW-1:0] win_idx;
  wire [SLOTS*20-1:0] act_a;
  wire [SLOTS*BW-1:0] act_b;
  wire [G-1:0] consume;
  wire [SLOTS*5-1:0] cur_state;
  wire busy;
  integer errors = 0;
  always #5 clk = ~clk;

  tia_engine #(.SLOTS(SLOTS), .WIN(WIN), .LAYOUT(LAYOUT), .G(G), .CMP_MODE(CMP_MODE), .K(K),
                  .STORE(STORE), .CPRE(CPRE), .TAGM(TAGM), .GTM(GTM), .NPS(NPS), .GE(GE), .NPSV(NPSV), .CFGL(CFGL), .ICG(ICG)) dut (
    .clk(clk), .rst_n(rst_n), .start(start), .halt_req(halt_req), .stall({SLOTS{1'b0}}), .halt_ack(halt_ack),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .gsig(gsig), .regs(regs),
    .flags(flags), .ftag(ftag), .fne(fne), .fire_valid(fire_valid), .win_idx(win_idx), .act_a(act_a), .act_b(act_b),
    .consume(consume), .cur_state(cur_state), .ready(ready), .busy(busy));

  task cfg(input integer addr, input [63:0] data);
    begin
      @(posedge clk); #1 cfg_we = 1; cfg_addr = addr; cfg_wdata = data;
      @(posedge clk); #1 cfg_we = 0;
    end
  endtask
  function [5:0] c(input integer sel, input integer pol);
    c = {sel[4:0], pol[0]};
  endfunction
  localparam [5:0] TRUE = 6'b000000, FALSE = 6'b000001;
  function [5:0] ev(input integer gi);   // condition on global signal gsig[gi] (pre-select j = gi)
    ev = {5'd16 + gi[4:0], 1'b0};
  endfunction
  function [63:0] rule(input integer ns, input [5:0] c0, input [5:0] c1, input [2:0] cons,
                       input [19:0] aa);
    begin
      rule = 0;
      rule[RW-1] = 1'b1;
      rule[RW-6 +: 5] = ns;
      rule[RW-7 -: 6] = c0;
      rule[RW-13 -: 6] = c1;
      if (NC == 3) rule[RW-19 -: 6] = TRUE;
      rule[O_CONS +: NC] = cons[NC-1:0];
      rule[O_ACTA +: 20] = aa;
      rule[O_ACTB +: BW] = aa[BW-1:0];
      if (NPS > 16) rule[O_ACTB +: NC] = 0;      // borrowed top sel bits (NPS=32 reference)
    end
  endfunction
  reg [63:0] iw [0:255];
  task idx(input integer slot, input integer state, input integer st, input integer cnt);
    integer e, wd;
    begin
      e = slot * 32 + state;
      wd = IBASE + e / EPW;
      iw[wd][(e % EPW) * 16 +: 16] = {4'd0, cnt[3:0], st[7:0]};
      cfg(wd, iw[wd]);
    end
  endtask
  task expect_fire(input integer s, input [19:0] aa, input [255:0] what);
    begin
      if (!fire_valid[s] || act_a[s*20 +: 20] !== aa) begin
        $display("FAIL %0s: slot %0d fire %b act_a %h (want %h)", what, s, fire_valid[s],
                 act_a[s*20 +: 20], aa);
        errors = errors + 1;
      end
    end
  endtask
  integer lat [0:SLOTS-1];
  task wait_ready_all;
    integer n, s, done;
    begin
      for (s = 0; s < SLOTS; s = s + 1) lat[s] = -1;
      n = 0; done = 0;
      while (!done && n < 400) begin
        @(posedge clk); #1 n = n + 1;
        done = 1;
        for (s = 0; s < SLOTS; s = s + 1) begin
          if (ready[s] && lat[s] < 0) lat[s] = n;
          if (!ready[s]) done = 0;
        end
      end
    end
  endtask
  task restart(input [1:0] cs_prio);
    integer s;
    begin
      rst_n = 0; gsig = 0; @(posedge clk); #1 rst_n = 1;
      for (s = 0; s < SLOTS; s = s + 1) cfg(12'h380 + s, (s == CS) ? cs_prio : 0);
      @(posedge clk); #1 start = 1; @(posedge clk); #1 start = 0;
      wait_ready_all;
    end
  endtask
  // event gsig[e] for one cycle; edges until slot s fires act_a == aa
  task measure(input integer e1, input integer e2, input integer s, input [19:0] aa,
               output integer n);
    begin
      gsig[e1] = 1; gsig[e2] = 1;
      n = 0;
      @(posedge clk); #1 n = 1; gsig[e1] = 0; gsig[e2] = 0;
      while (!(fire_valid[s] && act_a[s*20 +: 20] === aa) && n < 400) begin
        @(posedge clk); #1 n = n + 1;
      end
    end
  endtask

  integer s, j, r, n, lmin, lmax, want_max, base, chain_rr, chain_pr;
  initial begin
    for (r = 0; r < 256; r = r + 1) iw[r] = 0;
    repeat (2) @(posedge clk); #1 rst_n = 1;
    halt_req = {SLOTS{1'b1}};
    for (s = 0; s < SLOTS; s = s + 1)
      for (j = 0; j < NPS; j = j + 1) begin
        cfg(12'h200 + NPS * s + j, (s == 1 && j == 0) ? 20 : j);
        if (j < TAGM) cfg(12'h400 + 16 * s + j, 0);    // tag match off (config has no reset)
      end
    cfg(12'h300, {2'd0, 8'hff, 8'h55, 1'b0, 3'd2});     // slot 0 CU0: r2 == 0x55
    for (j = 0; j < GTM; j = j + 1) cfg(12'h480 + j, 0);  // global tag-match units off
    for (r = IBASE; r < 256; r = r + 1) cfg(r, 64'd0);   // all index entries: count 0
    // slot 0: state 0 @0..2, state 3 @10..12
    cfg(0, rule(0, ev(E_STAY0), TRUE, 3'b000, 20'h11111));
    cfg(1, rule(3, ev(E_ST3), TRUE, 3'b001, 20'habcde));
    cfg(2, rule(5, ev(E_ALL), TRUE, 3'b000, 20'h22222));
    cfg(10, rule(3, CMP_MODE == 4 && K > 0 ? c(CU0, 0) : ev(E_CUALT), TRUE, 3'b000, 20'h30010));
    cfg(11, rule(3, CMP_MODE == 4 ? c(Z0, 0) : TRUE, ev(E_Z0), 3'b000, 20'h30011));
    cfg(12, rule(5, ev(E_ALL), TRUE, 3'b000, 20'h3ffff));
    idx(0, 0, 0, 3); idx(0, 3, 10, 3);
    // slots 1..: state 0 at 16 + 4(s-1)
    for (s = 1; s < SLOTS; s = s + 1) begin
      base = 16 + 4 * (s - 1);
      if (s == 1) begin
        cfg(base, rule(0, c(16, 0), TRUE, 3'b001, 20'h44444));   // loc16 = gsig[20]
        cfg(base + 1, rule(5, ev(E_ALL), TRUE, 3'b000, 20'h45555));
        idx(1, 0, base, 2);
      end else begin
        cfg(base, rule(20, ev(E_CHAIN), TRUE, 3'b000, 20'hc0c0c));
        cfg(base + 1, rule(0, ev(E_BYTE), TRUE, 3'b000, 20'hb0b0b));
        cfg(base + 2, rule(5, ev(E_ALL), TRUE, 3'b000, 20'h55555 + s));
        idx(s, 0, base, 3);
      end
    end
    // state 5 of every slot: WIN never-firing rules at 40 + 8s
    for (s = 0; s < SLOTS; s = s + 1) begin
      for (j = 0; j < WIN; j = j + 1) cfg(40 + 8 * s + j, rule(6, FALSE, TRUE, 3'b000, 20'h77777));
      idx(s, 5, 40 + 8 * s, WIN);
    end
    // chain states 20..24 of the chain slot at 90 + 8i: rule 0 passes through, then fillers
    for (j = 0; j < 5; j = j + 1) begin
      cfg(90 + 8 * j, rule(21 + j, TRUE, TRUE, 3'b000, (j == 4) ? 20'hc5c5c : 20'hc1c1c + j));
      for (r = 1; r < WIN; r = r + 1) cfg(90 + 8 * j + r, rule(6, FALSE, TRUE, 3'b000, 20'h77777));
      idx(CS, 20 + j, 90 + 8 * j, WIN);
    end
    halt_req = 0;

    // ---- start
    restart(2'd0);
    $display("initial load of %0d slots: %0d cycles", SLOTS, lat[SLOTS-1]);

    // ---- slot 0 stay rule; slot 1 blocked by halt, then fires and consumes
    halt_req[1] = 1;
    gsig[E_STAY0] = 1; gsig[20] = 1;
    @(posedge clk); #1 @(posedge clk); #1;
    expect_fire(0, 20'h11111, "slot0 stay rule");
    if (fire_valid[1]) begin $display("FAIL: halted slot 1 fired"); errors = errors + 1; end
    if (!halt_ack[1]) begin $display("FAIL: no halt_ack"); errors = errors + 1; end
    halt_req[1] = 0;
    @(posedge clk); #1 @(posedge clk); #1;
    expect_fire(1, 20'h44444, "slot1 after halt release");
    if (!consume[20]) begin $display("FAIL: consume[20] not set"); errors = errors + 1; end
    gsig[E_STAY0] = 0; gsig[20] = 0;
    @(posedge clk); #1;
    // ---- tag-match pre-select: slot 1 entry 0 (psel 20 -> FIFO 4) as tag(FIFO 4) == 0xA
    if (TAGM > 0) begin
      halt_req[1] = 1; @(posedge clk); #1;
      cfg(12'h400 + 16 * 1 + 0, {4'hA, 1'b1});
      halt_req[1] = 0;
      ftag[4*4 +: 4] = 4'hA; fne[4] = 1;
      @(posedge clk); #1 @(posedge clk); #1;
      expect_fire(1, 20'h44444, "tag match");
      fne[4] = 0; @(posedge clk); #1 @(posedge clk); #1;
      if (fire_valid[1]) begin $display("FAIL: tag match fired on empty FIFO"); errors = errors + 1; end
      fne[4] = 1; ftag[4*4 +: 4] = 4'h5; @(posedge clk); #1 @(posedge clk); #1;
      if (fire_valid[1]) begin $display("FAIL: tag match fired on wrong tag"); errors = errors + 1; end
      gsig[20] = 1; @(posedge clk); #1 @(posedge clk); #1;
      if (fire_valid[1]) begin $display("FAIL: tag-match entry followed the global"); errors = errors + 1; end
      halt_req[1] = 1; @(posedge clk); #1;
      cfg(12'h400 + 16 * 1 + 0, 5'd0);         // back to the plain global
      halt_req[1] = 0; gsig[20] = 0; fne[4] = 0;
      @(posedge clk); #1 @(posedge clk); #1;
      $display("tag match: ok");
    end
    // ---- global tag-match unit 0 (replaces gsig[64-GTM]); slot 1 entry 0 points at it
    if (GTM > 0) begin
      halt_req[1] = 1; @(posedge clk); #1;
      cfg(12'h200 + NPS * 1 + 0, G - GTM);
      cfg(12'h480, {4'hC, 4'd9, 1'b1});         // tag(FIFO 9) == 0xC
      halt_req[1] = 0;
      ftag[9*4 +: 4] = 4'hC; fne[9] = 1;
      @(posedge clk); #1 @(posedge clk); #1;
      expect_fire(1, 20'h44444, "global tag match");
      if (G > 64 && consume[G-GTM] === 1'b1) begin $display("FAIL: level signal consumed"); errors = errors + 1; end
      fne[9] = 0; @(posedge clk); #1 @(posedge clk); #1;
      if (fire_valid[1]) begin $display("FAIL: global tag match fired on empty FIFO"); errors = errors + 1; end
      fne[9] = 1; ftag[9*4 +: 4] = 4'h3; @(posedge clk); #1 @(posedge clk); #1;
      if (fire_valid[1]) begin $display("FAIL: global tag match fired on wrong tag"); errors = errors + 1; end
      halt_req = {SLOTS{1'b1}}; @(posedge clk); #1;   // pre-select change: needs a reload (CPRE)
      cfg(12'h480, 0); cfg(12'h200 + NPS * 1 + 0, 20);
      fne[9] = 0; halt_req = 0;
      restart(2'd0);
      $display("global tag match: ok");
    end

    // ---- slot 0 -> state 3 (3 rules); early evaluation: first rule usable before ready
    regs[0*64 + 16 +: 8] = 8'h55;   // CU0 true from now on
    if (!(CMP_MODE == 4 && K > 0)) gsig[E_CUALT] = 1;   // rule @10 uses a global instead
    gsig[E_ST3] = 1;
    @(posedge clk); #1;
    expect_fire(0, 20'habcde, "state-change rule");
    if (!consume[E_ST3]) begin $display("FAIL: consume[%0d] not set", E_ST3); errors = errors + 1; end
    gsig[E_ST3] = 0;
    n = 0;
    while (!(fire_valid[0] && act_a[19:0] === 20'h30010) && n < 50) begin @(posedge clk); #1 n = n + 1; end
    $display("early evaluation: state-change edge -> first rule fired after %0d edges (ready=%b)", n, ready[0]);
    if (n != 4 || ready[0]) errors = errors + 1;
    while (!ready[0] && n < 50) begin @(posedge clk); #1 n = n + 1; end
    $display("reload latency (count 3): window resident %0d edges after the state change (want 5)", n);
    if (n != 5) errors = errors + 1;
    regs[0*64 + 16 +: 8] = 8'h54; gsig[E_CUALT] = 0; gsig[E_Z0] = 1;
    repeat (3) @(posedge clk); #1;
    expect_fire(0, 20'h30011, "r0==0 rule");
    gsig[E_Z0] = 0;
    if (CMP_MODE == 4 && K > 0) begin
      regs[0*64 + 16 +: 8] = 8'h55;
      repeat (3) @(posedge clk); #1;
      expect_fire(0, 20'h30010, "compare-unit rule");
      regs[0*64 + 16 +: 8] = 8'h00;
    end
    repeat (3) @(posedge clk); #1;

    // ---- latency 1: byte loop on the chain slot (resident rule)
    measure(E_BYTE, E_BYTE, CS, 20'hb0b0b, n);
    $display("LAT byte_loop %0d", n);
    if (n > 2) errors = errors + 1;
    repeat (2) @(posedge clk); #1;

    // ---- latency 3: all slots reload a full window at once
    gsig[E_ALL] = 1;
    @(posedge clk); #1;                   // state-change edge
    gsig[E_ALL] = 0;
    wait_ready_all;
    lmin = 999; lmax = 0;
    for (s = 0; s < SLOTS; s = s + 1) begin
      if (lat[s] < lmin) lmin = lat[s];
      if (lat[s] > lmax) lmax = lat[s];
    end
    want_max = (SLOTS - 1) * (WIN + 1) + WIN + 2;
    $display("LAT all_reload_best %0d", lmin);
    $display("LAT all_reload_worst %0d", lmax);
    if (lmin != WIN + 2 || lmax != want_max) begin
      $display("FAIL all-reload: best %0d (want %0d) worst %0d (want %0d)", lmin, WIN + 2, lmax, want_max);
      errors = errors + 1;
    end

    // ---- latency 2: 5-state chain on the chain slot, others reload a full window
    restart(2'd0);
    measure(E_CHAIN, E_ALL, CS, 20'hc5c5c, chain_rr);
    $display("LAT chain_equal_prio %0d", chain_rr);
    restart(2'd3);
    measure(E_CHAIN, E_ALL, CS, 20'hc5c5c, chain_pr);
    $display("LAT chain_high_prio %0d", chain_pr);
    // worst case for the urgent slot: a foreign reload was granted just before (non-preemptive)
    restart(2'd3);
    halt_req[CS] = 1;                      // the chain slot ignores the others' event
    gsig[E_ALL] = 1; @(posedge clk); #1 gsig[E_ALL] = 0;   // others change state one cycle earlier
    halt_req[CS] = 0;
    measure(E_CHAIN, E_CHAIN, CS, 20'hc5c5c, n);
    $display("LAT chain_high_prio_after_foreign %0d", n);
    if (n != 21 + WIN) begin $display("FAIL chain after foreign reload %0d != %0d", n, 21 + WIN); errors = errors + 1; end
    if (chain_pr != 21) begin $display("FAIL chain (high prio) %0d, want 21", chain_pr); errors = errors + 1; end
    if (cur_state[CS*5 +: 5] !== 5'd25) begin $display("FAIL chain end state %0d", cur_state[CS*5 +: 5]); errors = errors + 1; end

    if (errors == 0) $display("PASS tb_tia_engine L%0d S%0d W%0d STORE=%0d CMP_MODE=%0d K=%0d",
                              LAYOUT, SLOTS, WIN, STORE, CMP_MODE, K);
    else $display("FAIL tb_tia_engine: %0d errors", errors);
    $finish;
  end
  initial begin #2000000; $display("FAIL timeout"); $finish; end
endmodule
