// Self-check for xbar / xbar_sparse: random select programs, random inputs and contexts,
// outputs compared against a behavioural model.
`timescale 1ns/1ps
module tb_xbar;
  parameter M = 24;
  parameter N = 20;
  parameter C = 2;
  parameter LATCH = 0;
  parameter OREG = 0;
  parameter CTXMODE = 0;
  parameter SPARSE = -1;   // -1: full xbar; 0/1: xbar_sparse MODE
  parameter GS = 8;
  parameter CTXREG = 0;
  localparam NG = (N + GS - 1) / GS;
  localparam SW = $clog2(M), CW = (C > 1) ? $clog2(C) : 1;
  localparam CC = (SPARSE >= 0) ? 1 : C;
  localparam AW = (SPARSE >= 0) ? $clog2(N + (SPARSE ? 16 * NG : 0)) : $clog2(C * N);

  reg clk = 0, cfg_we = 0;
  reg [AW-1:0] cfg_addr = 0;
  reg [SW-1:0] cfg_wdata = 0;
  reg [(CTXMODE ? N : 1)*CW-1:0] ctx = 0;
  reg [M-1:0] in = 0;
  wire [N-1:0] out;
  always #5 clk = ~clk;

  generate
    if (SPARSE >= 0) begin : g_sp
      xbar_sparse #(.M(M), .N(N), .GS(GS), .MODE(SPARSE), .LATCH(LATCH)) dut (
        .clk(clk), .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .in(in), .out(out));
    end else begin : g_full
      xbar #(.M(M), .N(N), .C(C), .LATCH(LATCH), .OREG(OREG), .CTXMODE(CTXMODE), .CTXREG(CTXREG)) dut (
        .clk(clk), .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .ctx(ctx),
        .in(in), .out(out));
    end
  endgenerate

  integer sel [0:C*N-1];
  integer lsel [0:16*NG-1];
  integer n, c, t, errors = 0, cx, want, l;
  task cfg(input integer a, input integer d);
    begin @(posedge clk); #1 cfg_we = 1; cfg_addr = a; cfg_wdata = d; @(posedge clk); #1 cfg_we = 0; end
  endtask
  function integer model(input integer o);
    integer cc, ln;
    begin
      if (SPARSE == 0) model = in[((sel[o] * M / 16) + o / GS) % M];
      else if (SPARSE == 1) begin ln = (o / GS) * 16 + sel[o]; model = in[lsel[ln]]; end
      else begin
        cc = (C > 1) ? (CTXMODE ? ctx[o*CW +: CW] : ctx[CW-1:0]) : 0;
        model = in[sel[cc * N + o]];
      end
    end
  endfunction
  initial begin
    for (c = 0; c < CC; c = c + 1)
      for (n = 0; n < N; n = n + 1) begin
        sel[c*N + n] = (SPARSE >= 0) ? $urandom % 16 : $urandom % M;
        cfg(c * N + n, sel[c*N + n]);
      end
    if (SPARSE == 1)
      for (l = 0; l < 16 * NG; l = l + 1) begin lsel[l] = $urandom % M; cfg(N + l, lsel[l]); end
    for (t = 0; t < 200; t = t + 1) begin
      @(posedge clk); #1;
      in = {$urandom, $urandom, $urandom, $urandom};
      for (n = 0; n < (CTXMODE ? N : 1); n = n + 1) ctx[n*CW +: CW] = $urandom % C;
      #1;
      if (OREG || (CTXREG && C > 1)) begin @(posedge clk); #1; end
      for (n = 0; n < N; n = n + 1) begin
        want = model(n);
        if (out[n] !== want[0]) begin
          if (errors < 5) $display("FAIL t=%0d out[%0d]=%b want %0d", t, n, out[n], want);
          errors = errors + 1;
        end
      end
    end
    if (errors == 0) $display("PASS tb_xbar M=%0d N=%0d C=%0d LATCH=%0d OREG=%0d CTXMODE=%0d CTXREG=%0d SPARSE=%0d GS=%0d",
                              M, N, C, LATCH, OREG, CTXMODE, CTXREG, SPARSE, GS);
    else $display("FAIL tb_xbar: %0d errors", errors);
    $finish;
  end
endmodule
