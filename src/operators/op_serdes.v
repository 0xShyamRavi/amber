// M6 SerDes
// cfg: len-1[4:0] msb dir hb npre[1:0] preval nsuf[2:0] sufval par par_odd ld_edge[1:0] ab_edge[1:0]
// One "tick" = a strobe on sin1 (bit strobe, or half-bit strobe when hb). Data bits take 1 tick
// (2 when hb; RX samples on the second). Prefix/suffix lengths are in ticks (half-bits when hb).
// Start: TX when a word is valid (and, if ld_edge != 0, on that edge of sin2); RX on the ld_edge
// of sin2, or continuously when ld_edge == 0. Abort on the ab_edge of sin2.
// FULL = 0: data phase only (len, msb, dir), start on word valid (TX) / continuous (RX).
module op_serdes #(
  parameter WMAX = 32,
  parameter FULL = 1,
  parameter LATCH = 1
) (
  input             clk, rst_n,
  input             cfg_we,
  input  [3:0]      cfg_addr,
  input  [15:0]     cfg_wdata,
  input  [2:0]      sin,          // {ctl, tick, din}
  output [2:0]      sout,         // {active, bit strobe, dout}
  output [1:0]      ev,           // {error (parity/framing), word done}
  input  [WMAX-1:0] tx_word,
  input             tx_valid,
  output reg        tx_take,
  output [WMAX-1:0] rx_word,
  output reg        rx_valid
);
  localparam LW = $clog2(WMAX);
  localparam CW = FULL ? LW + 19 : LW + 2;
  wire [CW-1:0] c;
  op_cfg #(.CW(CW), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [LW-1:0] lm1 = c[LW-1:0];
  wire msb = c[LW], dir = c[LW+1];
  wire hb = FULL ? c[LW+2] : 1'b0;
  wire [1:0] npre = FULL ? c[LW+3 +: 2] : 2'd0;
  wire preval = FULL ? c[LW+5] : 1'b0;
  wire [2:0] nsuf = FULL ? c[LW+6 +: 3] : 3'd0;
  wire sufval = FULL ? c[LW+9] : 1'b0;
  wire par = FULL ? c[LW+10] : 1'b0;
  wire podd = FULL ? c[LW+11] : 1'b0;
  wire [1:0] lde = FULL ? c[LW+12 +: 2] : 2'd0;
  wire [1:0] abe = FULL ? c[LW+14 +: 2] : 2'd0;

  localparam S_IDLE = 3'd0, S_PRE = 3'd1, S_DATA = 3'd2, S_PAR = 3'd3, S_SUF = 3'd4;
  reg [2:0] st;
  reg [WMAX-1:0] sr;
  reg [LW-1:0] idx, nb;
  reg [2:0] pc;
  reg half, pacc, dq, err, done, bstb;
  reg [1:0] cq;
  wire tick = sin[1];
  wire ctl_r = cq[0] & ~cq[1], ctl_f = ~cq[0] & cq[1];
  wire ld_ev = (lde[0] & ctl_r) | (lde[1] & ctl_f);
  wire ab_ev = (abe[0] & ctl_r) | (abe[1] & ctl_f);
  wire go = dir ? (tx_valid && (lde == 0 || ld_ev)) : (lde == 0 || ld_ev);
  wire [LW-1:0] idx0 = msb ? lm1 : {LW{1'b0}};
  wire samp = !hb || half;                  // last tick of a data bit
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      st <= S_IDLE; sr <= 0; idx <= 0; nb <= 0; pc <= 0; half <= 0; pacc <= 0; dq <= 1'b1;
      err <= 0; done <= 0; bstb <= 0; cq <= 0; tx_take <= 0; rx_valid <= 0;
    end else begin
      cq <= {cq[0], sin[2]};
      tx_take <= 0; rx_valid <= 0; err <= 0; done <= 0; bstb <= 0;
      if (FULL && st != S_IDLE && ab_ev) st <= S_IDLE;
      else case (st)
        S_IDLE: begin
          dq <= FULL ? sufval : 1'b1;
          if (go) begin
            if (dir) begin sr <= tx_word; tx_take <= 1'b1; end
            idx <= idx0; nb <= 0; half <= 0; pacc <= podd; pc <= 0;
            st <= (FULL && npre != 0) ? S_PRE : S_DATA;
          end
        end
        S_PRE: if (tick) begin
          dq <= preval; pc <= pc + 1'b1;
          if (pc + 1'b1 == npre) st <= S_DATA;
        end
        S_DATA: if (tick) begin
          half <= hb ? ~half : 1'b0;
          if (dir) dq <= sr[idx];
          if (samp) begin
            bstb <= 1'b1;
            if (!dir) sr[idx] <= sin[0];
            pacc <= pacc ^ (dir ? sr[idx] : sin[0]);
            idx <= msb ? idx - 1'b1 : idx + 1'b1;
            nb <= nb + 1'b1;
            if (nb == lm1) begin
              pc <= 0;
              if (FULL && par) st <= S_PAR;
              else if (FULL && nsuf != 0) st <= S_SUF;
              else begin st <= S_IDLE; done <= 1'b1; if (!dir) rx_valid <= 1'b1; end
            end
          end
        end
        S_PAR: if (tick) begin
          half <= hb ? ~half : 1'b0;
          if (dir) dq <= pacc;
          if (samp) begin
            if (!dir && sin[0] != pacc) err <= 1'b1;
            if (nsuf != 0) st <= S_SUF; else begin st <= S_IDLE; done <= 1'b1; if (!dir) rx_valid <= 1'b1; end
          end
        end
        S_SUF: if (tick) begin
          dq <= sufval; pc <= pc + 1'b1;
          if (!dir && pc + 1'b1 == nsuf && sin[0] != sufval) err <= 1'b1;
          if (pc + 1'b1 == nsuf) begin st <= S_IDLE; done <= 1'b1; if (!dir) rx_valid <= 1'b1; end
        end
        default: st <= S_IDLE;
      endcase
    end
  assign sout = {st != S_IDLE, bstb, dq};
  assign ev = {err, done};
  assign rx_word = sr;
endmodule
