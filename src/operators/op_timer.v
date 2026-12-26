// M3 timer
// cfg: P[W] T[W] mode[2:0] edge[1:0] gpol oneshot
// modes: 0 rate (NCO: acc += P, lead = carry) 1 clock (period P+1, lead at wrap, trail at T,
// level = cnt < T) 2 resync (clock; an edge on sin0 loads cnt = T: sample-point phase)
// 3 gate (clock, counts only while sin0 == gpol) 4 pulse (level for T of every P+1; oneshot:
// one period per sin1 rising edge) 5 capture (sin0 edge: cap = cnt, cnt = 0, event)
// 6 timeout (sin0 edge restarts; event once at cnt == P).
// tick: count enable (shared prescaler output, or 1). FULL = 0: rate mode only.
module op_timer #(
  parameter W = 24,
  parameter FULL = 1,
  parameter CAP = 1,             // 0: no capture register (mode 5 still measures and pulses, no value)
  parameter LATCH = 1
) (
  input            clk, rst_n,
  input            cfg_we,
  input  [3:0]     cfg_addr,
  input  [15:0]    cfg_wdata,
  input            tick,
  input  [1:0]     sin,          // 0: edge/gate input, 1: trigger
  output [2:0]     sout,         // {level, trail, lead}
  output [1:0]     ev,           // {capture/timeout, wrap}
  output [W-1:0]   cap,          // word port (capture value)
  input            cap_en,       // 0: captures are not pushed (before the TIA start)
  input            cap_gone,     // the capture's FIFO entry was stored, dropped or discarded in this clock
  output           cap_push,     // the capture waits to be pushed; cap keeps its value until it is gone
  output           cap_lost      // a capture came while the previous one was still waiting: not stored
);
  localparam CW = FULL ? 2 * W + 7 : W;
  wire [CW-1:0] c;
  op_cfg #(.CW(CW), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [W-1:0] P = c[W-1:0];
  reg  [W-1:0] cnt;
  reg          lead, trail;
  generate
    if (!FULL) begin : g_min
      wire [W:0] s = {1'b0, cnt} + {1'b0, P};
      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin cnt <= 0; lead <= 0; end
        else begin lead <= tick & s[W]; if (tick) cnt <= s[W-1:0]; end
      assign sout = {2'b00, lead};
      assign ev = {1'b0, lead};
      assign cap = 0;
      assign cap_push = 1'b0; assign cap_lost = 1'b0;
    end else begin : g_full
      wire [W-1:0] T    = c[W +: W];
      wire [2:0]   mode = c[2*W +: 3];
      wire [1:0]   edg  = c[2*W + 3 +: 2];
      wire         gpol = c[2*W + 5];
      wire         osh  = c[2*W + 6];
      reg  [1:0]   s0, s1q;
      reg          run, lvl, evx, tod;
      reg  [W-1:0] capr;
      wire e0 = (edg[0] & s0[0] & ~s0[1]) | (edg[1] & ~s0[0] & s0[1]);
      wire capt = CAP && !cfg_we && mode == 5 && e0;      // an accepted capture edge
      reg  cpend;
      always @(posedge clk or negedge rst_n)
        if (!rst_n)        cpend <= 1'b0;
        else if (capt)     cpend <= cap_en;
        else if (cap_gone) cpend <= 1'b0;
      assign cap_push = cpend;
      assign cap_lost = capt && cpend && !cap_gone;
      wire trig = sin[1] & ~s1q[0];
      wire [W:0] s = {1'b0, cnt} + {1'b0, (mode == 0) ? P : {{(W-1){1'b0}}, 1'b1}};
      wire wrap = cnt >= P;            // >=: a stale count above a new period still wraps
      wire hitT = cnt == T;
      wire cen  = tick && (mode != 3 || s0[0] == gpol) && (mode != 4 || !osh || run);
      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin
          cnt <= 0; lead <= 0; trail <= 0; s0 <= 0; s1q <= 0; run <= 0; lvl <= 0; evx <= 0; tod <= 0; capr <= 0;
        end else begin
          s0 <= {s0[0], sin[0]}; s1q <= {s1q[0], sin[1]};
          lead <= 0; trail <= 0; evx <= 0;
          if (cfg_we) begin cnt <= 0; run <= 1'b0; tod <= 1'b0; end      // a config write restarts the timer
          else if (trig) begin run <= 1'b1; cnt <= 0; end
          if (cfg_we) ;
          else if (mode == 0) begin
            if (tick) begin cnt <= s[W-1:0]; lead <= s[W]; end
          end else if ((mode == 2 || mode == 6) && e0) begin
            cnt <= (mode == 2) ? T : {W{1'b0}}; tod <= 1'b0;
          end else if (mode == 5 && e0) begin
            if (CAP && !cap_lost) capr <= cnt; cnt <= 0; evx <= 1'b1;
          end else if (cen) begin
            if (wrap) begin
              if (mode == 6) begin if (!tod) begin evx <= 1'b1; tod <= 1'b1; end end
              else begin cnt <= 0; lead <= 1'b1; if (mode == 4 && osh) run <= 1'b0; end
            end else if (!(mode == 5 && &cnt)) cnt <= s[W-1:0];
            if (hitT) trail <= 1'b1;
          end
          lvl <= (mode == 4) ? (cnt < T) && (!osh || run) : (cnt < T);
        end
      assign sout = {lvl, trail, lead};
      assign ev = {evx, lead};
      assign cap = CAP ? capr : {W{1'b0}};
    end
  endgenerate
endmodule
