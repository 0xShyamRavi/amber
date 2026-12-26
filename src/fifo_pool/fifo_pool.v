// C2 (round 2, D-POOL): shared FIFO pool in one single-port SRAM macro.
// smoke-tested only.
//
// MODE 0: 1 KiB of entries in RM_IHPSG13_1P_256x48 (4 entries of 12 bits per word, written
//         with the bit mask) -> 1024 entries.
// MODE 1: 2 KiB of entries in RM_IHPSG13_1P_1024x32 (2 entries per word, bits 0-11 and 16-27)
//         -> 2048 entries.
// Entry = 8 data + 4 tag bits. NF logical FIFOs (8 or 16), each a ring of 2^k entries at an
// aligned base (engineer's choice: power-of-2 sizes keep the pointers wrap-free), configured
// at cfg_addr = f with cfg_wdata = {k[3:0], base[AW-1:0]} (latches when STORE = 1, written only
// while the FIFO is idle/halted).
//
// Push side: valid/ready (push_ready[f] is the arbiter grant; the producer holds its entry
// until accepted). Pop side: every FIFO has a SKID-entry (1 or 2) flop skid buffer that the pool prefetches
// into, so the head (data, tag, not-empty) is a flop output for the rule engine and the reader.
// One port, one round-robin arbiter over NF write requests and NF prefetch requests.
// SRAM timing: a read granted in cycle t is on DOUT in cycle t+1 and lands in the skid at the
// end of t+1.
//
// TXN = 1 (transactions as pointer shadows):
//   wcommit/wdrop: pushes are visible to the reader only after commit; drop discards them.
//   rrelease/rrewind: popped entries are freed only on release; rewind flushes the skid and
//   re-reads from the last release point.
//   txn_en[f] = 0 makes f a plain FIFO: the four strobes are ignored, entries are visible at once and
//   popped entries are free at once. Change it only while the FIFO is empty and idle.
//   A commit waits while an entry is presented on push[f], so that it covers that entry too.
module fifo_pool #(
  parameter NF = 16,
  parameter MODE = 0,
  parameter TXN = 0,
  parameter STORE = 1,
  parameter PART = 0,                // 1: fixed equal partitions, no base/size config
  parameter [NF-1:0] TXNM = {NF{1'b1}},  // with TXN = 1: which FIFOs have transactions
  parameter SKID = 2                 // read-side prefetch entries per FIFO (1 or 2)
) (
  input                   clk, rst_n,
  input                   cfg_we,
  input  [4:0]            cfg_addr,
  input  [15:0]           cfg_wdata,
  input  [NF-1:0]         push,
  input  [NF*12-1:0]      din,
  output [NF-1:0]         push_ready,
  output [NF-1:0]         full,
  input  [NF-1:0]         pop,
  output [NF*12-1:0]      dout,
  output [NF-1:0]         empty,
  output [NF-1:0]         head_land,        // a new head becomes valid at the end of this clock (SKID = 1)
  input  [NF-1:0]         txn_en,
  input  [NF-1:0]         wcommit, wdrop, rrelease, rrewind,
  output [NF-1:0]         discard, rewound  // a drop / rewind takes effect on this FIFO in this clock
);
  localparam AW    = MODE ? 11 : 10;          // entry address
  localparam WAW   = MODE ? 10 : 8;           // word address
  localparam LW    = MODE ? 1 : 2;            // log2(entries per word)
  localparam DWW   = MODE ? 32 : 48;          // word width
  localparam LP    = MODE ? 16 : 12;          // lane pitch in the word
  localparam FW    = $clog2(NF);
  localparam RRW   = FW + 1;

  genvar f;
  // ---------------- per-FIFO state ----------------
  wire [NF*(AW+1)-1:0] wr_a, rd_a;
  wire [NF-1:0]        wreq, rreq;
  wire [NF*AW-1:0]     waddr_e, raddr_e;      // entry addresses of the next write / prefetch

  // arbiter
  reg  [RRW-1:0]       rr;
  wire [2*NF-1:0]      req = {rreq, wreq};
  reg                  any;
  integer i;
  // round robin: lowest request at or above the pointer, else the lowest request overall
  wire [2*NF-1:0] above = req & ~((({{(2*NF-1){1'b0}}, 1'b1}) << rr) - 1'b1);
  reg  [RRW-1:0]  gidx;
  reg             hit_a;
  always @* begin
    gidx = 0; hit_a = |above; any = |req;
    for (i = 2 * NF - 1; i >= 0; i = i - 1)
      if (hit_a ? above[i] : req[i]) gidx = i;
  end
  always @(posedge clk or negedge rst_n)
    if (!rst_n) rr <= 0;
    else if (any) rr <= (gidx == 2 * NF - 1) ? 0 : gidx + 1'b1;

  wire          g_wr = any && gidx < NF;        // write grant (index < NF)
  wire [RRW-1:0] gr   = gidx - NF;
  wire [FW-1:0] gsel  = (gidx < NF) ? gidx[FW-1:0] : gr[FW-1:0];
  wire [AW-1:0] g_e  = g_wr ? waddr_e[gsel*AW +: AW] : raddr_e[gsel*AW +: AW];
  wire [11:0]   g_d  = din[gsel*12 +: 12];

  // ---------------- SRAM ----------------
  wire [DWW-1:0] s_dout;
  wire [WAW-1:0] s_addr = g_e[AW-1:LW];
  wire [LW-1:0]  s_lane = g_e[LW-1:0];
  reg  [DWW-1:0] s_din, s_bm;
  always @* begin
    s_din = 0; s_bm = 0;
    for (i = 0; i < (1 << LW); i = i + 1) begin
      s_din[i*LP +: 12] = g_d;
      if (s_lane == i) s_bm[i*LP +: 12] = 12'hfff;
    end
  end
  generate
    if (MODE == 0) begin : g_m0
      RM_IHPSG13_1P_256x48_c2_bm_bist u_mem (
        .A_CLK(clk), .A_MEN(any), .A_WEN(g_wr), .A_REN(any && !g_wr), .A_ADDR(s_addr),
        .A_DIN(s_din), .A_DLY(1'b1), .A_DOUT(s_dout), .A_BM(s_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(8'd0), .A_BIST_DIN(48'd0), .A_BIST_BM(48'd0));
    end else begin : g_m1
      RM_IHPSG13_1P_1024x32_c2_bm_bist u_mem (
        .A_CLK(clk), .A_MEN(any), .A_WEN(g_wr), .A_REN(any && !g_wr), .A_ADDR(s_addr),
        .A_DIN(s_din), .A_DLY(1'b1), .A_DOUT(s_dout), .A_BM(s_bm),
        .A_BIST_CLK(1'b0), .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0),
        .A_BIST_REN(1'b0), .A_BIST_ADDR(10'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
    end
  endgenerate

  // read in flight: lands in FIFO rf_f's skid at the end of the next cycle
  reg           rf_v;
  reg [FW-1:0]  rf_f;
  reg [LW-1:0]  rf_l;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin rf_v <= 1'b0; rf_f <= 0; rf_l <= 0; end
    else begin rf_v <= any && !g_wr; rf_f <= gsel; rf_l <= s_lane; end
  wire [11:0] rf_d = s_dout[rf_l*LP +: 12];

  // ---------------- FIFOs ----------------
  generate
    for (f = 0; f < NF; f = f + 1) begin : g_fifo
      localparam HAS_T = TXN && TXNM[f];
      wire          T = HAS_T && txn_en[f];
      wire [3:0]    k;
      wire [AW-1:0] base;
      if (PART) begin : g_fix
        assign k = AW - FW; assign base = f << (AW - FW);
      end else begin : g_cfg
        wire [4 + AW - 1:0] cfgw;
        tia_store #(.W(4 + AW), .LATCH(STORE)) u_cfg (
          .clk(clk), .en(cfg_we && cfg_addr == f), .d(cfg_wdata[4 + AW - 1:0]), .q(cfgw));
        assign k = cfgw[AW +: 4]; assign base = cfgw[AW-1:0];
      end
      wire [AW:0]   size = {{AW{1'b0}}, 1'b1} << k;
      wire [AW-1:0] mask = size[AW-1:0] - 1'b1;
      reg  [AW:0] wr, rd;
      wire [AW:0] wc, rc;
      wire        wgnt = g_wr && gsel == f && any;
      wire        rgnt = any && !g_wr && gsel == f;
      wire        land = rf_v && rf_f == f;

      // skid buffer (SKID entries)
      reg  [11:0] sk0, sk1;
      reg  [1:0]  cnt;
      reg         infl;                      // prefetch issued, landing next cycle
      wire        flush = T && rrewind[f];
      wire        do_pop = pop[f] && cnt != 0 && !flush;
      wire        do_land = land && infl && !flush;

      wire [AW:0] used  = wr - rc;
      assign full[f]  = used == size;
      wire [AW:0] avail = wc - rd;
      assign wreq[f]  = push[f] && !full[f] && !(T && wdrop[f]);
      assign rreq[f]  = avail != 0 && ({1'b0, cnt} + infl) < SKID && !flush;
      assign push_ready[f] = wgnt;
      assign waddr_e[f*AW +: AW] = (base & ~mask) | (wr[AW-1:0] & mask);
      assign raddr_e[f*AW +: AW] = (base & ~mask) | (rd[AW-1:0] & mask);
      assign dout[f*12 +: 12] = sk0;
      assign empty[f] = cnt == 0;
      assign head_land[f] = do_land;
      assign rewound[f] = flush;
      assign discard[f] = T && wdrop[f];

      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin cnt <= 0; infl <= 1'b0; end
        else begin
          infl <= rgnt;
          if (flush) cnt <= 0;
          else case ({do_land, do_pop})
            2'b10: begin
              if (cnt == 0 || SKID == 1) sk0 <= rf_d; else sk1 <= rf_d;
              cnt <= cnt + 1'b1;
            end
            2'b01: begin if (SKID > 1) sk0 <= sk1; cnt <= cnt - 1'b1; end
            2'b11: begin
              if (cnt == 1 || SKID == 1) sk0 <= rf_d; else begin sk0 <= sk1; sk1 <= rf_d; end
            end
            default: ;
          endcase
        end

      if (HAS_T) begin : g_txn
        reg [AW:0] wcr, rcr, rp;
        reg        cwait;                    // a commit waits for a presented entry
        wire       want = T && (wcommit[f] || cwait) && !wdrop[f];
        always @(posedge clk or negedge rst_n)
          if (!rst_n) begin wr <= 0; rd <= 0; wcr <= 0; rcr <= 0; rp <= 0; cwait <= 1'b0; end
          else begin
            if (discard[f]) wr <= wcr; else if (wgnt) wr <= wr + 1'b1;
            cwait <= want && push[f];
            if (!T || (want && !push[f])) wcr <= wr;
            if (flush) begin rd <= rcr; rp <= rcr; end
            else begin
              if (rgnt) rd <= rd + 1'b1;
              if (!T) rp <= rd; else if (do_pop) rp <= rp + 1'b1;
            end
            if (!T) rcr <= rd; else if (rrelease[f] && !flush) rcr <= rp;
          end
        assign wc = T ? wcr : wr; assign rc = T ? rcr : rd;
      end else begin : g_plain
        always @(posedge clk or negedge rst_n)
          if (!rst_n) begin wr <= 0; rd <= 0; end
          else begin
            if (wgnt) wr <= wr + 1'b1;
            if (rgnt) rd <= rd + 1'b1;
          end
        assign wc = wr; assign rc = rd;      // space is free once prefetched into the skid
      end
      assign wr_a[f*(AW+1) +: AW+1] = wr;
      assign rd_a[f*(AW+1) +: AW+1] = rd;
    end
  endgenerate
endmodule
