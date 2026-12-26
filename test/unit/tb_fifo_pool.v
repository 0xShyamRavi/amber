// C2 self-check: NF FIFOs with random producers (valid held until push_ready), random
// consumers, and (TXN) random commit/drop/release/rewind. A per-FIFO model with absolute
// pointers (wr, wc, rp, rc) checks every popped entry and the full flag.
`timescale 1ns/1ps
module tb_fifo_pool;
  parameter NF = 8;
  parameter MODE = 0;
  parameter TXN = 1;
  parameter PART = 0;
  parameter K = 4;
  parameter [NF-1:0] TXNM = {NF{1'b1}};
  parameter SKID = 2;                         // ring size 2^K entries per FIFO (PART=1: set K = AW - log2 NF)
  localparam AW = MODE ? 11 : 10;
  reg clk = 0, rst_n = 0, cfg_we = 0;
  reg [4:0] cfg_addr = 0; reg [15:0] cfg_wdata = 0;
  reg [NF-1:0] push = 0, pop = 0, wcommit = 0, wdrop = 0, rrelease = 0, rrewind = 0;
  reg [NF*12-1:0] din = 0;
  wire [NF-1:0] push_ready, full, empty; wire [NF*12-1:0] dout;
  always #5 clk = ~clk;
  fifo_pool #(.NF(NF), .MODE(MODE), .TXN(TXN), .STORE(0), .PART(PART), .TXNM(TXNM), .SKID(SKID)) dut (.clk(clk), .rst_n(rst_n),
    .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .push(push), .din(din),
    .push_ready(push_ready), .full(full), .pop(pop), .dout(dout), .empty(empty),
    .txn_en(ten), .discard(), .rewound(), .head_land(), .wcommit(wcommit), .wdrop(wdrop), .rrelease(rrelease), .rrewind(rrewind));
  reg [11:0] q [0:NF-1][0:4095];
  integer wr [0:NF-1], wc [0:NF-1], rp [0:NF-1], rc [0:NF-1];
  integer f, t, errors = 0, pops = 0, pushes = 0;
  reg [NF-1:0] ten = {NF{1'b1}}, cw = 0;       // cw: a commit waits for a presented entry
  function tx(input integer f); tx = TXN && TXNM[f] && ten[f]; endfunction
  function hx(input integer f); hx = TXN && TXNM[f]; endfunction
  initial begin
    for (f = 0; f < NF; f = f + 1) begin wr[f] = 0; wc[f] = 0; rp[f] = 0; rc[f] = 0; end
    repeat (2) @(posedge clk); #1 rst_n = 1;
    for (f = 0; f < NF; f = f + 1) begin
      cfg_we = 1; cfg_addr = f; cfg_wdata = (K << AW) | (f << K); @(posedge clk); #1;
    end
    cfg_we = 0;
    for (t = 0; t < 40000; t = t + 1) begin
      if (t == 13000 || t == 26000) begin : reen       // drain, then change the transaction enables
        push = 0; pop = {NF{1'b1}}; wdrop = 0; rrewind = 0; wcommit = {NF{1'b1}}; rrelease = {NF{1'b1}};
        repeat (40 * NF * (1 << K) / 16 + 200) @(posedge clk); #1;
        if (!(&empty)) begin $display("FAIL not drained"); errors = errors + 1; end
        pop = 0; wcommit = 0; rrelease = 0; cw = 0;
        ten = (t == 13000) ? {NF{4'b0101}} : {NF{1'b1}};
        for (f = 0; f < NF; f = f + 1) begin wr[f] = 0; wc[f] = 0; rp[f] = 0; rc[f] = 0; end
        repeat (2) @(posedge clk); #1;
      end
      for (f = 0; f < NF; f = f + 1) begin
        if (!push[f] && ($urandom % 4 == 0)) begin push[f] = 1; din[f*12 +: 12] = $urandom; end
        pop[f] = ($urandom % 3 == 0);
        wcommit[f] = hx(f) && ($urandom % 4 == 0); wdrop[f] = hx(f) && ($urandom % 37 == 0);
        rrelease[f] = hx(f) && ($urandom % 4 == 0); rrewind[f] = hx(f) && ($urandom % 41 == 0);
        if (tx(f) && wdrop[f]) push[f] = 0;        // a producer that drops abandons its pending entry
      end
      #1;
      for (f = 0; f < NF; f = f + 1) begin
        if (pop[f] && !empty[f] && !(tx(f) && rrewind[f]) && dout[f*12 +: 12] !== q[f][rp[f] % 4096]) begin
          if (errors < 8) $display("FAIL t=%0d f=%0d pop %h want %h (rp %0d wc %0d)", t, f,
                                   dout[f*12 +: 12], q[f][rp[f] % 4096], rp[f], wc[f]);
          errors = errors + 1;
        end
        if (pop[f] && !empty[f] && !(tx(f) && rrewind[f]) && rp[f] >= wc[f]) begin
          if (errors < 8) $display("FAIL t=%0d f=%0d popped beyond commit", t, f); errors = errors + 1;
        end
        if (tx(f) && full[f] !== ((wr[f] - rc[f]) == (1 << K))) begin
          if (errors < 8) $display("FAIL t=%0d f=%0d full %b (wr %0d rc %0d)", t, f, full[f], wr[f], rc[f]);
          errors = errors + 1;
        end
      end
      @(posedge clk);
      for (f = 0; f < NF; f = f + 1) begin : upd
        integer nwr, nwc, nrp, nrc;
        nwr = wr[f]; nwc = wc[f]; nrp = rp[f]; nrc = rc[f];
        if (tx(f) && wdrop[f]) nwr = wc[f];
        else if (push_ready[f]) begin q[f][wr[f] % 4096] = din[f*12 +: 12]; nwr = wr[f] + 1; pushes = pushes + 1; end
        if (tx(f) && rrewind[f]) nrp = rc[f];
        else if (pop[f] && !empty[f]) begin nrp = rp[f] + 1; pops = pops + 1; end
        if ((wcommit[f] || cw[f]) && !wdrop[f] && !push[f]) nwc = wr[f];
        cw[f] = tx(f) && (wcommit[f] || cw[f]) && !wdrop[f] && push[f];
        if (rrelease[f] && !rrewind[f]) nrc = rp[f];
        if (!tx(f)) begin nwc = nwr; nrc = nrp; end
        wr[f] = nwr; wc[f] = nwc; rp[f] = nrp; rc[f] = nrc;
        if (push_ready[f]) push[f] = 0;
      end
      #1;
    end
    if (errors == 0 && pops > 1000) $display("PASS tb_fifo_pool NF=%0d MODE=%0d TXN=%0d TXNM=%h SKID=%0d (%0d pushes, %0d pops)", NF, MODE, TXN, TXNM, SKID, pushes, pops);
    else $display("FAIL tb_fifo_pool: %0d errors, %0d pops", errors, pops);
    $finish;
  end
endmodule
