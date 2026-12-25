// 1-bit crossbars for the Amber stream-operator graph (round 2, T1-B).
//
//
// Config port (engineer's choice): cfg_we, cfg_addr, cfg_wdata[SW-1:0]. One select word per
// output per context, binary encoded (SW = clog2(M) bits). Select storage is written only
// under global halt (D-QUIESCE): latch variants (LATCH=1) are false paths in STA. Context
// switching (setctx) only changes `ctx`, never the select storage.

// Full crossbar: out[n] = in[sel[ctx][n]].
//   C contexts of select storage; CTXMODE 0: one global ctx input, 1: a ctx per output.
//   OREG 1 registers the outputs. CTXREG 1 registers the ctx input inside the crossbar (a
//   context switch takes effect one clock later). cfg_addr = c * N + n.
module xbar #(
  parameter M = 48,
  parameter N = 48,
  parameter C = 1,
  parameter LATCH = 0,
  parameter OREG = 0,
  parameter CTXMODE = 0,
  parameter CTXREG = 0,
  parameter SW = $clog2(M),
  parameter CW = (C > 1) ? $clog2(C) : 1,
  parameter AW = $clog2(C * N)
) (
  input                         clk,
  input                         cfg_we,
  input  [AW-1:0]               cfg_addr,
  input  [SW-1:0]               cfg_wdata,
  input  [(CTXMODE ? N : 1)*CW-1:0] ctx,
  input  [M-1:0]                in,
  output [N-1:0]                out
);
  genvar n, c;
  wire [N-1:0] o;
  wire [(CTXMODE ? N : 1)*CW-1:0] ctx_i;
  generate
    if (CTXREG && C > 1) begin : g_ctxr
      reg [(CTXMODE ? N : 1)*CW-1:0] cq;
      always @(posedge clk) cq <= ctx;
      assign ctx_i = cq;
    end else begin : g_ctxc
      assign ctx_i = ctx;
    end
    for (n = 0; n < N; n = n + 1) begin : g_out
      wire [C*SW-1:0] s;
      for (c = 0; c < C; c = c + 1) begin : g_ctx
        tia_store #(.W(SW), .LATCH(LATCH)) u_sel (
          .clk(clk), .en(cfg_we && cfg_addr == c * N + n), .d(cfg_wdata), .q(s[c*SW +: SW]));
      end
      wire [CW-1:0] cx = CTXMODE ? ctx_i[n*CW +: CW] : ctx_i[CW-1:0];
      wire [SW-1:0] sel = (C > 1) ? s[cx*SW +: SW] : s[SW-1:0];
      assign o[n] = in[sel];
    end
    if (OREG) begin : g_reg
      reg [N-1:0] q;
      always @(posedge clk) q <= o;
      assign out = q;
    end else begin : g_comb
      assign out = o;
    end
  endgenerate
endmodule
