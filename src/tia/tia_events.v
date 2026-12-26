// A5 (round 2): event capture for one slot (or one global event group), NEV events.
//
//   MODE 1 (latched): ev_q[i] is set by a one-cycle event pulse ev_in[i] and held until the
//     rule engine consumes it (consume[i], registered winner output) or an event-clear action
//     (evclr[i]). An event arriving in the same cycle as its consume wins (it is a new event).
//     OVF = 1 adds a sticky per-event overflow bit (event arrived while still latched), cleared
//     by ovf_clr (host).
//   MODE 2 (frozen, ): every position has the latch plus a mode bit (config,
//     written under halt, false path): 1 = latched event as MODE 1, 0 = level (FIFO status,
//     operator busy: ev_q follows ev_in registered, consume ignored). One sticky global
//     overflow flag (a latched event arrived while still set and not consumed), host-readable,
//     cleared by ovf_clr. Mode word: cfg_we & cfg_sel writes cfg_wdata[NEV-1:0].
//     kill[i] discards an event that arrives at latched position i in this clock.
//   MODE 0 (pulse): ev_q = ev_in registered for one cycle; no consume, no hold. A rule must be
//     resident and evaluating in that cycle or the event is lost.
module tia_events #(
  parameter CFGL = 1,     // mode-bit storage (tia_store LATCH style)
  parameter NEV = 32,
  parameter MODE = 1,
  parameter OVF = 0
) (
  input                 clk, rst_n,
  input  [NEV-1:0]      ev_in,
  input  [NEV-1:0]      consume,
  input  [NEV-1:0]      evclr,
  input  [NEV-1:0]      kill,        // MODE 2: latched positions forget the event arriving now (use with evclr)
  input                 ovf_clr,
  input                 cfg_we,      // MODE 2: write the mode word
  input  [NEV-1:0]      cfg_wdata,
  output reg [NEV-1:0]  ev_q,
  output [NEV-1:0]      mode,        // MODE 2: the mode word (1 = latched)
  output [NEV-1:0]      ovf          // MODE 2: ovf[0] = global sticky overflow
);
  generate
    if (MODE == 2) begin : g_mode
      wire [NEV-1:0] lm;                     // 1 = latched event, 0 = level
      wire [NEV-1:0] in = ev_in & ~(kill & lm);
      assign mode = lm;
      tia_store #(.W(NEV), .LATCH(CFGL)) u_lm (.clk(clk), .en(cfg_we), .d(cfg_wdata), .q(lm));
      always @(posedge clk or negedge rst_n)
        if (!rst_n) ev_q <= {NEV{1'b0}};
        else        ev_q <= in | (ev_q & ~(consume | evclr) & lm);
      reg go;
      always @(posedge clk or negedge rst_n)
        if (!rst_n)       go <= 1'b0;
        else if (ovf_clr) go <= 1'b0;
        else              go <= go | |(in & ev_q & lm & ~consume & ~evclr);
      assign ovf = {{(NEV-1){1'b0}}, go};
    end else if (MODE == 1) begin : g_lat
      assign mode = {NEV{1'b1}};
      always @(posedge clk or negedge rst_n)
        if (!rst_n) ev_q <= {NEV{1'b0}};
        else        ev_q <= ev_in | (ev_q & ~(consume | evclr));
      if (OVF) begin : g_ovf
        reg [NEV-1:0] o;
        always @(posedge clk or negedge rst_n)
          if (!rst_n)       o <= {NEV{1'b0}};
          else if (ovf_clr) o <= {NEV{1'b0}};
          else              o <= o | (ev_in & ev_q & ~consume & ~evclr);
        assign ovf = o;
      end else begin : g_no
        assign ovf = {NEV{1'b0}};
      end
    end else begin : g_pulse
      assign mode = {NEV{1'b0}};
      always @(posedge clk or negedge rst_n)
        if (!rst_n) ev_q <= {NEV{1'b0}};
        else        ev_q <= ev_in;
      assign ovf = {NEV{1'b0}};
    end
  endgenerate
endmodule
