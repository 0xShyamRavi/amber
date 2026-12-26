// Operator smoke tests (spec v2): one realistic use per type, self-checking.
`timescale 1ns/1ps
module tb_operators;
  parameter LATCH = 1;
  reg clk = 0, rst_n = 0;
  always #5 clk = ~clk;
  reg [3:0] ca = 0; reg [15:0] cd = 0;
  reg [10:0] we = 0;
  integer errors = 0;
  task check(input [255:0] what, input [63:0] got, input [63:0] want);
    if (got !== want) begin $display("FAIL %0s: got %0h want %0h", what, got, want); errors = errors + 1; end
  endtask
  // write n 16-bit words of v to operator k (one write per 2 clocks: the LATCH=2 hold rule)
  task wcfg(input integer k, input [255:0] v, input integer n);
    integer j;
    for (j = 0; j < n; j = j + 1) begin
      @(posedge clk); #1 ca = j; cd = v[16*j +: 16]; we[k] = 1; @(posedge clk); #1 we[k] = 0; @(posedge clk); #1;
    end
  endtask
  // tick generator: one-clock pulse every 4 clocks
  reg [1:0] tc = 0; always @(posedge clk) tc <= tc + 1'b1;
  wire tick4 = tc == 2'd3;

  // ---------------- timer ----------------
  reg [1:0] tsin = 0; reg ttick = 1;
  wire [2:0] tso; wire [1:0] tev; wire [23:0] tcap;
  op_timer #(.W(24), .FULL(1), .LATCH(LATCH)) u_tim (.clk(clk), .rst_n(rst_n), .cfg_we(we[0]), .cfg_addr(ca),
    .cfg_wdata(cd), .tick(ttick), .sin(tsin), .sout(tso), .ev(tev), .cap(tcap), .cap_en(1'b1), .cap_gone(1'b1), .cap_push(), .cap_lost());
  // twin without the capture register (CAP = 0): same events and outputs, cap stays 0
  wire [2:0] tso0; wire [1:0] tev0; wire [23:0] tcap0; integer tmis = 0, tcapnz = 0;
  op_timer #(.W(24), .FULL(1), .CAP(0), .LATCH(LATCH)) u_tim0 (.clk(clk), .rst_n(rst_n), .cfg_we(we[0]), .cfg_addr(ca),
    .cfg_wdata(cd), .tick(ttick), .sin(tsin), .sout(tso0), .ev(tev0), .cap(tcap0), .cap_en(1'b1), .cap_gone(1'b1), .cap_push(), .cap_lost());
  always @(negedge clk) if (rst_n) begin
    if ({tso0, tev0} !== {tso, tev}) tmis = tmis + 1;
    if (tcap0 !== 0) tcapnz = tcapnz + 1;
  end
  function [255:0] tcfg(input [23:0] P, input [23:0] T, input [2:0] mode, input [1:0] edg);
    tcfg = {201'b0, 1'b0, 1'b0, edg, mode, T, P};
  endfunction
  integer nl, nt, nh, i, k, t0, t1;

  // ---------------- SerDes TX -> RX (UART 8E1) ----------------
  wire [2:0] txo, rxo; wire [1:0] txev, rxev; wire tx_take, rx_valid; wire [31:0] rx_word;
  reg [31:0] tx_word = 0; reg tx_valid = 0;
  wire line = txo[0];
  op_serdes #(.WMAX(32), .FULL(1), .LATCH(LATCH)) u_tx (.clk(clk), .rst_n(rst_n), .cfg_we(we[1]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin({1'b0, tick4, 1'b0}), .sout(txo), .ev(txev), .tx_word(tx_word), .tx_valid(tx_valid),
    .tx_take(tx_take), .rx_word(), .rx_valid());
  op_serdes #(.WMAX(32), .FULL(1), .LATCH(LATCH)) u_rx (.clk(clk), .rst_n(rst_n), .cfg_we(we[2]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin({line, tick4, line}), .sout(rxo), .ev(rxev), .tx_word(32'd0), .tx_valid(1'b0),
    .tx_take(), .rx_word(rx_word), .rx_valid(rx_valid));
  // {abe, lde, podd, par, sufval, nsuf, preval, npre, hb, dir, msb, lm1[4:0]}
  function [255:0] scfg(input dir, input [1:0] lde);
    scfg = {232'b0, 2'b00, lde, 1'b0, 1'b1, 1'b1, 3'd1, 1'b0, 2'd1, 1'b0, dir, 1'b0, 5'd7};
  endfunction

  // ---------------- run counter: stuff (insert) -> unstuff (delete) ----------------
  reg [63:0] rsrc; integer rsi = 0, rci = 0; reg [63:0] rcol = 0;
  wire [1:0] ra_o, rb_o, ra_ev, rb_ev;
  op_run #(.FULL(1), .LATCH(LATCH)) u_ra (.clk(clk), .rst_n(rst_n), .cfg_we(we[3]), .cfg_addr(ca), .cfg_wdata(cd),
    .sin({tick4, rsrc[rsi % 64]}), .sout(ra_o), .ev(ra_ev));
  op_run #(.FULL(1), .LATCH(LATCH)) u_rb (.clk(clk), .rst_n(rst_n), .cfg_we(we[4]), .cfg_addr(ca), .cfg_wdata(cd),
    .sin({tick4, ra_o[0]}), .sout(rb_o), .ev(rb_ev));
  reg run_on = 0; integer nstuff = 0, nserr = 0;
  always @(posedge clk) if (run_on) begin
    if (ra_o[1]) rsi <= rsi + 1;                         // source advances on the gated strobe
    if (tick4 && !ra_o[1]) nstuff <= nstuff + 1;
    if (rb_o[1] && rci < 64) begin rcol[rci] <= rb_o[0]; rci <= rci + 1; end
    if (rb_ev[1]) nserr <= nserr + 1;
  end

  // ---------------- glue: NRZI encode (cell 0) -> decode (cell 1) ----------------
  reg gdata = 0; wire [7:0] gout; reg [3:0] gsel = 0;
  wire [31:0] gin = {24'b0, 1'b0, tick4, gout[0], gout[0], 1'b0, tick4, 1'b0, gdata};
  op_glue #(.NC(8), .FULL(1), .LATCH(LATCH)) u_gl (.clk(clk), .rst_n(rst_n), .cfg_we(we[5]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin(gin), .sout(gout));
  // LOC = 1 twin: 2 crossbar inputs per cell; cell 1's i1 comes from cell 0 (neighbour), i3 is own q
  wire [1:0] gout2; integer gmis = 0;
  op_glue #(.NC(2), .FULL(1), .LOC(1), .LATCH(LATCH)) u_gl2 (.clk(clk), .rst_n(rst_n), .cfg_we(we[5]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin({tick4, gout2[0], tick4, gdata}), .sout(gout2));
  always @(negedge clk) if (rst_n && gk > 0 && gout2 !== gout[1:0]) gmis = gmis + 1;
  // local link mux bank: 3 muxes of 4
  reg [11:0] msrc = 0; wire [2:0] my;
  op_lmux #(.NM(3), .NS(4), .LATCH(LATCH)) u_lm (.clk(clk), .cfg_we(we[10]), .cfg_addr(ca), .cfg_wdata(cd), .src(msrc), .y(my));
  reg [15:0] lut_enc, lut_dec;
  reg [63:0] gsrc, gcol; integer gi = 0, gk = 0;

  // ---------------- table FSM ----------------
  reg tbl_we = 0; reg [5:0] tbl_addr = 0; reg [15:0] tbl_wd = 0; reg [2:0] fcode = 0; reg [2:0] fstb = 0;
  wire [3:0] fout; wire fev;
  op_tfsm #(.OW(4), .NDS(4), .FULL(1), .LATCH(LATCH)) u_fsm (.clk(clk), .rst_n(rst_n), .cfg_we(we[6]),
    .cfg_addr(ca[1:0]), .cfg_wdata(cd), .tbl_we(tbl_we), .tbl_addr(tbl_addr), .tbl_wdata(tbl_wd),
    .sin({fstb, fcode}), .sout(fout), .ev(fev));

  // ---------------- linear unit: CRC-32 ----------------
  reg [2:0] lsin = 0; wire [0:0] lo; wire lev;
  op_lin #(.W(32), .FULL(1), .LATCH(LATCH)) u_lin (.clk(clk), .rst_n(rst_n), .cfg_we(we[7]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin(lsin), .sout(lo), .ev(lev));
  function [31:0] rev32(input [31:0] x); integer b; for (b = 0; b < 32; b = b + 1) rev32[b] = x[31-b]; endfunction
  integer nlev = 0; always @(posedge clk) if (lev) nlev <= nlev + 1;

  // ---------------- pattern matcher: 64-bit chain ----------------
  reg [1:0] psin = 0; wire pa_bit, pa_m, pb_bit, pb_m, pb_ev; wire [0:0] pa_o, pb_o; wire [3:0] pb_tag;
  op_pm #(.W(32), .CHAIN(1), .LATCH(LATCH)) u_pa (.clk(clk), .rst_n(rst_n), .cfg_we(we[8]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin(psin), .sout(pa_o), .ev(), .tag(), .chain_bit_in(1'b0), .chain_match_in(1'b0),
    .chain_bit_out(pa_bit), .chain_match_out(pa_m));
  op_pm #(.W(32), .CHAIN(1), .LATCH(LATCH)) u_pb (.clk(clk), .rst_n(rst_n), .cfg_we(we[9]), .cfg_addr(ca),
    .cfg_wdata(cd), .sin(psin), .sout(pb_o), .ev(pb_ev), .tag(pb_tag), .chain_bit_in(pa_bit),
    .chain_match_in(pa_m), .chain_bit_out(pb_bit), .chain_match_out(pb_m));
  integer npm = 0; always @(posedge clk) if (pb_ev) npm <= npm + 1;
  reg [63:0] pre;

  integer crc_bits;
  reg [31:0] r_end;
  reg [7:0] msg [0:8];
  initial begin
    #22 rst_n = 1;
    // ===== timer =====
    wcfg(0, tcfg(24'h200000, 0, 3'd0, 2'd0), 4);                       // rate: carry every 8 ticks
    nl = 0; repeat (80) begin @(posedge clk); #1 if (tso[0]) nl = nl + 1; end
    check("timer rate leads in 80", nl, 10);
    wcfg(0, tcfg(24'd9, 24'd4, 3'd1, 2'd0), 4);                         // clock: period 10, level 4/10
    repeat (20) @(posedge clk);
    nl = 0; nt = 0; nh = 0;
    repeat (100) begin @(posedge clk); #1 nl = nl + tso[0]; nt = nt + tso[1]; nh = nh + tso[2]; end
    check("timer clock leads", nl, 10); check("timer clock trails", nt, 10); check("timer clock level", nh, 40);
    wcfg(0, tcfg(24'hffffff, 0, 3'd5, 2'd1), 4);                        // capture on rising sin0
    for (k = 0; k < 3; k = k + 1) begin
      repeat (36) @(posedge clk); #1 tsin[0] = 1; @(posedge clk); #1 tsin[0] = 0;
      @(posedge clk); @(posedge clk); #1 if (k == 1) t0 = tcap; if (k == 2) t1 = tcap;
    end
    check("timer capture period", t1, t0); if (t0 < 30 || t0 > 40) begin $display("FAIL capture value %0d", t0); errors = errors + 1; end
    wcfg(0, tcfg(24'd20, 0, 3'd6, 2'd3), 4);                            // timeout 20, any edge restarts
    nl = 0;
    for (k = 0; k < 10; k = k + 1) begin repeat (8) begin @(posedge clk); #1 nl = nl + tev[1]; end tsin[0] = ~tsin[0]; end
    check("timeout while active", nl, 0);
    repeat (60) begin @(posedge clk); #1 nl = nl + tev[1]; end
    check("timeout once", nl, 1);
    // ===== SerDes UART 8E1 =====
    wcfg(1, scfg(1, 2'd0), 2); wcfg(2, scfg(0, 2'd2), 2);               // RX starts on falling edge of the line
    for (k = 0; k < 4; k = k + 1) begin
      @(posedge clk); #1 tx_word = 8'hA5 ^ (k * 8'h37); tx_valid = 1;
      @(posedge clk); while (!tx_take) @(posedge clk); #1 tx_valid = 0;
      t0 = 0; while (!rx_valid && t0 < 400) begin @(posedge clk); t0 = t0 + 1; end
      #1 check("uart rx word", rx_word[7:0], 8'hA5 ^ (k * 8'h37)); check("uart parity err", rxev[1], 0);
      repeat (12) @(posedge clk);
    end
    // ===== run counter stuffing: N = 6 ones (val 3), insert -> delete =====
    rsrc = 64'hFFF0_FF3F_0FFF_FFA5;
    wcfg(3, {235'b0, 2'd3, 2'd1, 1'b1, 16'd6}, 2);                       // insert, tick input, count ones
    wcfg(4, {235'b0, 2'd3, 2'd2, 1'b1, 16'd6}, 2);                       // delete
    @(posedge clk); #1 run_on = 1;
    while (rci < 64) @(posedge clk);
    #1 check("unstuffed stream", rcol, rsrc); check("stuff errors", nserr, 0);
    if (nstuff < 5) begin $display("FAIL too few stuff bits %0d", nstuff); errors = errors + 1; end
    run_on = 0;
    // ===== glue NRZI =====
    for (i = 0; i < 16; i = i + 1) begin
      lut_enc[i] = i[0] ? i[3] : ~i[3];                                  // d ? q : ~q   (USB: 0 toggles)
      lut_dec[i] = (i[1] == i[0]);                                       // line == previous line
    end
    wcfg(5, {236'b0, 1'b1, 1'b1, 1'b0, 1'b1, lut_enc}, 2);               // cell 0: ensel oreg fb
    @(posedge clk); #1 ca = 2; cd = lut_dec; we[5] = 1; @(posedge clk); #1 we[5] = 0; @(posedge clk);
    #1 ca = 3; cd = 16'b1110; we[5] = 1; @(posedge clk); #1 we[5] = 0;  // cell 1: ensel oreg dly
    gsrc = 64'h0123_4567_89AB_CDEF ^ 64'hF0F0;
    gk = 0; gi = 0;
    while (gk < 60) begin
      @(posedge clk);
      if (tick4) begin
        // after this step, decoder q holds bit gi-1
        if (gi >= 2) begin gcol[gk] = gout[1]; gk = gk + 1; end
        #1 gdata = gsrc[gi]; gi = gi + 1;
      end
    end
    // decoder output collected after step gi holds bit (gi-1)-1 = gi-2 ... compare 60 bits with a 1-bit lag
    for (i = 0; i < 58; i = i + 1) if (gcol[i + 1] !== gsrc[i]) begin
      if (errors < 20) $display("FAIL nrzi bit %0d got %b want %b", i, gcol[i + 1], gsrc[i]); errors = errors + 1; end
    // ===== table FSM: geo 0, states 0..7, entry {ev, dsel 2, out 4, ns 5}: s -> s+1, out = s+1, dwell = strobe 1 =====
    wcfg(6, 256'd0, 1);
    for (i = 0; i < 64; i = i + 1) begin
      @(posedge clk); #1 tbl_addr = i; tbl_wd = {4'b0, (i[5:3] == 3'd7), 2'd1, 1'b0, i[5:3] + 3'd1, 2'b0, i[5:3] + 3'd1};
      tbl_we = 1; @(posedge clk); #1 tbl_we = 0;
    end
    fcode = 3'd5;
    repeat (10) @(posedge clk); #1 check("fsm holds without dwell strobe", fout, 0);
    nl = 0;
    for (k = 1; k <= 9; k = k + 1) begin
      fstb[0] = 1; @(posedge clk); #1 fstb[0] = 0; nl = nl + fev; repeat (3) @(posedge clk); #1 nl = nl + fev;
      check("fsm out", fout, k % 8);
    end
    check("fsm ev at state 7", nl, 1);
    // ===== CRC-32 of "123456789" (LSB first per byte, MSB-first register) =====
    msg[0]="1"; msg[1]="2"; msg[2]="3"; msg[3]="4"; msg[4]="5"; msg[5]="6"; msg[6]="7"; msg[7]="8"; msg[8]="9";
    // {xout, mode, lm1, res, init, poly}
    wcfg(7, {148'b0, 1'b0, 2'd0, 5'd31, 32'hC704DD7B, 32'hFFFFFFFF, 32'h04C11DB7}, 7);
    @(posedge clk); #1 lsin[2] = 1; @(posedge clk); #1 lsin[2] = 0; @(posedge clk);
    for (i = 0; i < 9; i = i + 1) for (k = 0; k < 8; k = k + 1) begin
      #1 lsin[0] = msg[i][k]; lsin[1] = 1; @(posedge clk); #1 lsin[1] = 0;
    end
    r_end = u_lin.r;
    check("crc32(123456789)", rev32(~r_end), 32'hCBF43926);
    nlev = 0;
    // append the FCS: ~r sent MSB of the register first -> the register must reach the residue
    for (k = 31; k >= 0; k = k - 1) begin #1 lsin[0] = ~r_end[k]; lsin[1] = 1; @(posedge clk); #1 lsin[1] = 0; end
    @(posedge clk); #1 check("crc residue", u_lin.r, 32'hC704DD7B); check("crc residue event", nlev, 1);
    // ===== pattern matcher: Ethernet preamble + SFD (64 bits, LSB first per byte) =====
    pre = 64'hD555_5555_5555_5555;                                        // byte 0 = first sent (0x55) ... byte 7 = 0xD5
    // after 64 strobes: A.sr[j] = b[63-j], B.sr[j] = b[31-j], where b[n] = pre[n] (bit n sent n-th)
    begin : pm_cfg
      reg [31:0] pa, pb; integer j;
      for (j = 0; j < 32; j = j + 1) begin pa[j] = pre[63-j]; pb[j] = pre[31-j]; end
      wcfg(8, {187'b0, 1'b0, 4'h0, 32'hFFFFFFFF, pa}, 5);
      wcfg(9, {187'b0, 1'b1, 4'hA, 32'hFFFFFFFF, pb}, 5);
    end
    for (i = 0; i < 64; i = i + 1) begin #1 psin = {1'b1, 1'b0}; @(posedge clk); end
    for (i = 0; i < 64; i = i + 1) begin #1 psin = {1'b1, pre[i]}; @(posedge clk); end
    #1 psin = 0; repeat (3) @(posedge clk);
    check("preamble+SFD match events", npm, 1); check("matcher tag", pb_tag, 4'hA);

    // ===== T2b variants =====
    check("timer CAP=0 twin mismatches", tmis, 0); check("timer CAP=0 cap nonzero", tcapnz, 0);
    check("glue LOC=1 twin mismatches", gmis, 0);
    wcfg(10, {250'b0, 2'd2, 2'd1, 2'd3}, 1);                              // mux0 <- src 3, mux1 <- 1, mux2 <- 2
    for (i = 0; i < 16; i = i + 1) begin
      #1 msrc = {i[3:0], i[3:0] ^ 4'h5, ~i[3:0]}; #1
      check("lmux", my, {msrc[8 + 2], msrc[4 + 1], msrc[3]});
    end

    if (errors == 0) $display("PASS tb_operators LATCH=%0d", LATCH);
    else $display("FAIL tb_operators: %0d errors", errors);
    $finish;
  end
endmodule
