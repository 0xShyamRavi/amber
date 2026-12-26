// Timer: 16-bit counter with eight modes.
//
// Ports: sin = {trig, edge}; sout = {level, trail, lead}; ev = {capture done / expired, wrap}.
// All outputs are registered: they show in the clock after the tick that caused them.
//
//   mode  name      behaviour (one count per tick)
//   0     RATE      cnt += P; lead on each carry; level = cnt[15]
//   1, 7  CLOCK     cnt = 0..P; lead at the wrap, trail when cnt becomes T, level = cnt < T
//   2     RESYNC    CLOCK; an accepted edge loads T, then further edges are ignored for B ticks
//   3     GATE      CLOCK that counts only while edge == gpol
//   4     PULSE     CLOCK; oneshot: one period per restart; wclk: counts clocks while cnt < T
//   5     CAPTURE   an accepted edge stores the ticks since the previous one in cap and restarts; ev1
//   6     TIMEOUT   an accepted edge or a restart arms it; ev1 once when cnt reaches P; level = still running
//
// Tick: every clock (psel = 0) or the shared prescaler's tick (psel = 1).
// trig: tmode = 0: a rising edge restarts (count 0, nothing counted in that clock). tmode = 1: held at 0, level low, while high; restarts when it falls.
//
// Config words: 0 P, 1 T, 2 {cpush, wclk, tmode, psel, oneshot, gpol, esel[1:0], mode[2:0]}, 3 B[7:0].
// esel: bit 0 accepts rising, bit 1 falling edges. A write to word 2 restarts the timer.
//
// Capture push (CAP = 1, cpush = 1): the capture goes to the FIFO as two entries, low byte with tag 0, then
// high byte with tag 1. Until both are gone a new capture is not stored (cap_lost), though ev1 still fires.
module op_timer #(
  parameter CAP = 1,             // 0: no capture register: mode 5 still restarts and fires ev1, cap = 0
  parameter LATCH = 1
) (
  input            clk, rst_n,
  input            cfg_we,
  input  [3:0]     cfg_addr,
  input  [15:0]    cfg_wdata,
  input            tick,         // prescaler tick
  input  [1:0]     sin,
  output [2:0]     sout,
  output [1:0]     ev,
  output [15:0]    cap,
  input            cap_en,       // 0: captures are not pushed (before the TIA start)
  input            cap_gone,     // the entry on cap_entry is stored, dropped or discarded in this clock
  output           cap_push,     // an entry waits
  output [11:0]    cap_entry,
  output           cap_lost      // a capture came while the previous one still waited
);
  wire [55:0] c;
  op_cfg #(.CW(56), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [15:0] P = c[15:0], T = c[31:16];
  wire [2:0]  mode  = c[34:32];
  wire [1:0]  esel  = c[36:35];
  wire        gpol  = c[37], osh = c[38], psel = c[39], tmode = c[40], wclk = c[41], cpush = c[42];
  wire [7:0]  B     = c[55:48];
  wire        restart_cfg = cfg_we && cfg_addr == 4'd2;

  wire m_rate = mode == 3'd0, m_sync = mode == 3'd2, m_gate = mode == 3'd3, m_pulse = mode == 3'd4,
       m_cap  = mode == 3'd5, m_tout = mode == 3'd6;
  wire m_clk  = !(m_rate || m_cap || m_tout);          // the CLOCK family

  // ---------------- inputs ----------------
  reg  pe, pt;                                          // edge and trig one clock ago
  wire edge_ok = (esel[0] & sin[0] & ~pe) | (esel[1] & ~sin[0] & pe);
  wire hold    = tmode & sin[1];
  wire go      = tmode ? pt & ~sin[1] : sin[1] & ~pt;   // restart
  wire tk      = !psel || tick;

  // ---------------- counter ----------------
  reg  [15:0] cnt;
  reg  [7:0]  blank;
  reg         run, armed, expired;
  reg         ge_t;                                     // cnt >= T
  wire [7:0]  b0    = go ? 8'd0 : blank;
  wire        run0  = run | go;
  wire        arm0  = armed | go;
  wire        exp0  = expired & ~go;
  wire        below = ~ge_t & |T;                       // cnt < T
  wire        load  = m_sync && edge_ok && b0 == 8'd0;
  wire        step  = go ? 1'b0 :                       // a restart loads 0; its own clock does not count
                      m_rate || m_cap ? tk :
                      m_tout ? tk && arm0 && !exp0 :
                      (tk || (m_pulse && wclk && below)) && !(m_gate && sin[0] != gpol) && !(m_pulse && osh && !run0);
  wire [16:0] sum   = {1'b0, cnt} + {1'b0, m_rate ? P : 16'd1};
  wire        at_p  = cnt >= P;
  wire        wrap  = m_clk && at_p;
  wire        done  = m_tout && !edge_ok && step && (at_p || sum[15:0] == P);      // the time-out expires
  wire [15:0] csat  = (step && !(m_cap && sum[16])) ? sum[15:0] : cnt;             // capture stops at 0xFFFF
  wire [15:0] cn    = load ? T :
                      go || (edge_ok && (m_cap || m_tout)) || (step && wrap) ? 16'd0 : csat;
  wire        run_n = run0 && !(m_pulse && osh && step && wrap);
  wire        lt_n  = cn < T;
  reg         lead, trail, level, ev1;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      pe <= 1'b0; pt <= 1'b0; cnt <= 16'd0; blank <= 8'd0; run <= 1'b0; armed <= 1'b0; expired <= 1'b0;
      ge_t <= 1'b0; lead <= 1'b0; trail <= 1'b0; level <= 1'b0; ev1 <= 1'b0;
    end else begin
      pe <= sin[0]; pt <= sin[1];
      if (restart_cfg || hold) begin
        cnt <= 16'd0; blank <= 8'd0; ge_t <= 1'b0; lead <= 1'b0; trail <= 1'b0; level <= 1'b0; ev1 <= 1'b0;
        if (restart_cfg) begin run <= 1'b0; armed <= 1'b0; expired <= 1'b0; end
      end else begin
        cnt     <= cn;
        ge_t    <= !lt_n;
        blank   <= load ? B : (m_sync && tk && b0 != 8'd0) ? b0 - 8'd1 : b0;
        run     <= run_n;
        armed   <= arm0 || (m_tout && edge_ok);
        expired <= m_tout ? !edge_ok && (exp0 || done) : exp0;
        lead    <= m_rate ? step && sum[16] : step && wrap && !load;
        trail   <= m_clk && step && !load && cn == T;
        level   <= m_rate ? cn[15] :
                   m_clk  ? lt_n && !(m_pulse && osh && !run_n) :
                   m_tout && (edge_ok || (arm0 && !exp0 && !done));
        ev1     <= (m_cap && edge_ok) || done;
      end
    end
  assign sout = {level, trail, lead};
  assign ev   = {ev1, lead};

  // ---------------- capture ----------------
  generate
    if (CAP) begin : g_cap
      reg  [15:0] capr;
      reg  [1:0]  wait_n;                               // entries left: 2 low byte next, 1 high byte next
      wire last = wait_n == 2'd0 || (wait_n == 2'd1 && cap_gone);
      wire take = m_cap && edge_ok && !hold && !restart_cfg;
      always @(posedge clk or negedge rst_n)
        if (!rst_n) begin capr <= 16'd0; wait_n <= 2'd0; end
        else begin
          if (take && (last || !cpush)) capr <= csat;
          if (take && last && cpush && cap_en) wait_n <= 2'd2;
          else if (cap_gone && wait_n != 2'd0) wait_n <= wait_n - 2'd1;
        end
      assign cap       = capr;
      assign cap_push  = wait_n != 2'd0;
      assign cap_entry = wait_n[1] ? {4'd0, capr[7:0]} : {4'd1, capr[15:8]};
      assign cap_lost  = take && cpush && !last;
    end else begin : g_no
      assign cap = 16'd0; assign cap_push = 1'b0; assign cap_entry = 12'd0; assign cap_lost = 1'b0;
    end
  endgenerate
endmodule
