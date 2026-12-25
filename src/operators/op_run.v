// M1 run/duration counter
// cfg: N[NW] tsel mode[1:0] val[1:0]
// Counts ticks (clock, or sin1 when tsel) on which din "continues the run": val 0/1 = same as
// the previous bit; 2 = din is 0; 3 = din is 1. The count saturates at 2^CNT-1.
// mode 0 flag: event when the count reaches N. 1 insert (TX stuffing): after N, the next tick
// outputs the opposite bit and suppresses the strobe out (the source holds its bit). 2 delete
// (RX unstuffing): after N, the next tick's bit is dropped (strobe out suppressed); event 1 if it
// is not the opposite bit. dout = din except while inserting; sstb = tick except when stuffing.
// FULL = 0: flag mode only.
module op_run #(
  parameter CNT = 16,
  parameter NW = 16,
  parameter FULL = 1,
  parameter LATCH = 1,
  parameter OREG = 0            // 1: register sout (one clock per crossbar hop; )
) (
  input           clk, rst_n,
  input           cfg_we,
  input  [3:0]    cfg_addr,
  input  [15:0]   cfg_wdata,
  input  [1:0]    sin,          // {tick, din}
  output [1:0]    sout,         // {sstb, dout}
  output [1:0]    ev            // {stuff error, flag}
);
  localparam CW = NW + 5;
  wire [CW-1:0] c;
  op_cfg #(.CW(CW), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [NW-1:0] N = c[NW-1:0];
  wire tsel = c[NW];
  wire [1:0] mode = FULL ? c[NW+1 +: 2] : 2'd0;
  wire [1:0] val = c[NW+3 +: 2];
  reg [CNT-1:0] cnt;
  reg prev, flag, serr, stuff;
  wire tick = tsel ? sin[1] : 1'b1;
  wire din = sin[0];
  wire cont = val[1] ? (din == val[0]) : (din == prev);
  wire [CNT-1:0] cnt_n = cont ? (&cnt ? cnt : cnt + 1'b1) : (val[1] ? {CNT{1'b0}} : {{(CNT-1){1'b0}}, 1'b1});
  wire stuffing = FULL && stuff && mode != 0;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin cnt <= 0; prev <= 0; flag <= 0; serr <= 0; stuff <= 0; end
    else begin
      flag <= 0; serr <= 0;
      if (tick) begin
        if (stuffing) begin
          stuff <= 1'b0;
          // the stuffed/deleted bit is the opposite of the run: the run restarts from it
          prev <= ~prev; cnt <= val[1] ? {CNT{1'b0}} : {{(CNT-1){1'b0}}, 1'b1};
          if (mode == 2 && din == prev) serr <= 1'b1;
        end else begin
          prev <= din; cnt <= cnt_n;
          if (cnt_n == N && cnt != N) flag <= 1'b1;
          if (FULL && mode != 0 && cnt_n == N) stuff <= 1'b1;
        end
      end
    end
  wire [1:0] so_c = {tick & ~stuffing, (stuffing && mode == 1) ? ~prev : din};
  generate
    if (OREG) begin : g_or
      reg [1:0] so_q;
      always @(posedge clk or negedge rst_n) if (!rst_n) so_q <= 0; else so_q <= so_c;
      assign sout = so_q;
    end else begin : g_oc
      assign sout = so_c;
    end
  endgenerate
  assign ev = {serr, flag};
endmodule
