// SerDes: shift register with framing, one direction at a time (dir = 1: transmit).
//
// Ports: sin = {ctl, tick, din}; sout = {active, bstb, dout}; ev = {error, word done}.
// All outputs are registered: they show in the clock after the tick that caused them.
//
// Frame: npre ticks of preval, len data bits, parity (0 / 1 bit), nsuf ticks of sufval.
// A data or parity bit takes one tick, or two with hb = 1 (transmit launches on the first, receive samples
// on the second). Prefix and suffix always count ticks.
//
//   start  transmit: a frame starts when a word waits and...   receive: a frame starts...
//   0      at once                                             continuously, word after word
//   1, 2   ctl rises / falls, then a burst                     on the ctl edge, then continuously
//   3      ctl is high                                         when din leaves sufval (UART start bit)
//   abort: bit 0 on a ctl rise, bit 1 on a ctl fall: back to idle, the word in progress is lost.
//
// Words and FIFO entries: up to 12 bits are one entry. Longer words are entries of 8 bits in wire order, the
// last one right-aligned and marked with tag bit 3. So 12 bits of shift register are enough for 32-bit words.
//
// Config words: 0 {em[1:0], hb, dir, msb, len-1[4:0]}, 1 {pmode[2:0], sufval, nsuf[3:0], preval, npre[3:0]},
// 2 {tagm[1:0], rearm, abort[1:0], start[1:0]}, 3 nw[7:0]. A write to word 0 restarts.
// em: tick counts 0 every high clock, 1 rising edges, 2 falling, 3 both.
// pmode: 0 none, 1 even, 2 odd, 3 mark, 4 space. ev0 fires on every (nw + 1)-th word of a transfer.
module op_serdes #(
  parameter LATCH = 1
) (
  input             clk, rst_n,
  input             cfg_we,
  input  [3:0]      cfg_addr,
  input  [15:0]     cfg_wdata,
  input  [2:0]      sin,
  output [2:0]      sout,
  output [1:0]      ev,
  input  [11:0]     tx_word,      // head of the transmit FIFO
  input             tx_valid,
  output reg        tx_take,      // pops it, one clock after it was copied
  input             rx_en,        // 0: received words are not pushed (before the TIA start)
  input             rx_gone,      // the entry on rx_entry is stored, dropped or discarded in this clock
  output            rx_push,      // an entry waits
  output [11:0]     rx_entry,
  output            rx_lost       // an entry came while the previous one still waited (also ev1)
);
  // ---------------- configuration ----------------
  wire [55:0] c;
  op_cfg #(.CW(56), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we), .addr(cfg_addr), .wdata(cfg_wdata), .q(c));
  wire [4:0] lm1    = c[4:0];
  wire       msb    = c[5], dir = c[6], hb = c[7];
  wire [1:0] em     = c[9:8];
  wire [3:0] npre   = c[19:16];
  wire       preval = c[20];
  wire [3:0] nsuf   = c[24:21];
  wire       sufval = c[25];
  wire [2:0] pmode  = c[28:26];
  wire [1:0] start  = c[33:32], abort = c[35:34];
  wire       rearm  = c[36];
  wire [1:0] tagm   = c[38:37];
  wire [7:0] nw     = c[55:48];
  wire       long   = lm1 >= 5'd12;                    // more than one entry per word
  wire       par    = pmode != 3'd0 && pmode <= 3'd4;

  // ---------------- inputs ----------------
  reg  ptick, pctl, we0_q;
  wire restart = (cfg_we && cfg_addr == 4'd0) || we0_q; // the second clock: the new settings are in
  wire din   = sin[0];
  wire tick  = em == 2'd0 ? sin[1] : (em[0] & sin[1] & ~ptick) | (em[1] & ~sin[1] & ptick);
  wire ctl_r = sin[2] & ~pctl, ctl_f = ~sin[2] & pctl;
  wire start_ev = (start == 2'd1 && ctl_r) || (start == 2'd2 && ctl_f);
  wire abort_ev = (abort[0] & ctl_r) | (abort[1] & ctl_f);

  // ---------------- state ----------------
  localparam IDLE = 3'd0, PRE = 3'd1, DATA = 3'd2, PAR = 3'd3, SUF = 3'd4;
  reg [2:0]  st;
  reg [11:0] sr;                                        // the entry in progress
  reg [4:0]  nb;                                        // data bits done
  reg [3:0]  pc;                                        // prefix / suffix ticks done
  reg [7:0]  wcnt;                                      // words since the last ev0
  reg        half, pacc, perr, ferr, first;
  reg        tail;                                      // idle after a frame: the last bit stays until a tick
  reg        more;                                      // transmit: a burst goes on when the FIFO head is valid
  reg        dout, bstb, ev0, ev1;

  wire [2:0] st_first = npre != 4'd0 ? PRE : DATA;
  wire       rx_cont  = !dir && start == 2'd0;          // receives without ever being idle
  wire [2:0] s        = st == IDLE && rx_cont ? st_first : st;

  // ---------------- position of the current bit in its entry ----------------
  wire       last_ent = !long || nb[4:3] == lm1[4:3];
  wire [3:0] j    = long ? {1'b0, nb[2:0]} : nb[3:0];
  wire [3:0] jmax = !long ? lm1[3:0] : last_ent ? {1'b0, lm1[2:0]} : 4'd7;
  wire [3:0] idx  = msb ? jmax - j : j;
  wire       ent_end  = j == jmax;
  wire       word_end = ent_end && last_ent;

  // ---------------- data path ----------------
  wire        samp   = !hb || half;                     // last tick of a bit
  wire        reload = dir && s == DATA && tick && !half && long && nb[4:3] != 2'd0 && nb[2:0] == 3'd0;
  wire [11:0] tx_src = reload ? tx_word : sr;
  wire        tx_bit = tx_src[idx];
  wire [11:0] sr_rx  = (j == 4'd0 ? 12'd0 : sr) | ({11'd0, din} << idx);
  wire        pbit   = pmode == 3'd3 || (pmode == 3'd1 && pacc) || (pmode == 3'd2 && !pacc);

  // ---------------- end of the frame ----------------
  wire data_end = s == DATA && tick && samp && word_end;
  wire par_end  = s == PAR && tick && samp;
  wire suf_end  = s == SUF && tick && (pc + 4'd1 == nsuf || (!dir && rearm));
  wire dead     = reload && !tx_valid;                     // the next entry of a long word is missing
  wire aborted  = (st != IDLE || more) && abort_ev;
  wire done     = !aborted && ((data_end && !par && nsuf == 4'd0) || (par_end && nsuf == 4'd0) || suf_end);
  wire perr_n   = perr || (par_end && din != pbit);
  wire ferr_n   = ferr || (s == SUF && tick && din != sufval);

  // ---------------- received entries ----------------
  wire        rx_mid  = !aborted && !dir && s == DATA && tick && samp && ent_end && !last_ent;
  wire        rx_done = done && !dir;
  wire [11:0] rx_data = s == DATA ? sr_rx : sr;
  wire [3:0]  rx_tag  = long          ? {rx_done, 3'd0} :
                        lm1 >= 5'd8   ? rx_data[11:8] :
                        tagm == 2'd1  ? (first ? rx_data[3:0] : 4'd0) :
                                        {first, 1'b0, perr_n, ferr_n};
  push_hold #(.W(12)) u_hold (.clk(clk), .rst_n(rst_n), .in_v((rx_mid || rx_done) && rx_en),
    .d({rx_tag, rx_data[7:0]}), .gone(rx_gone), .push(rx_push), .q(rx_entry), .lost(rx_lost));

  // ---------------- start of a frame ----------------
  // The FIFO head is stale while a pop is on its way. A burst then waits a clock or two (more).
  wire tx_stale = tx_take || reload;
  wire tx_ok   = tx_valid && !tx_stale;
  wire tx_go   = dir && st == IDLE && (start == 2'd0 || start_ev || more || (start == 2'd3 && sin[2]));
  wire tx_next = dir && done && start != 2'd3;          // the next word follows with no idle tick
  wire tx_load = (tx_go || tx_next) && tx_ok;
  wire rx_din  = !dir && st == IDLE && start == 2'd3 && tick && din != sufval;   // this is prefix tick 1
  wire [7:0] wc = start_ev ? 8'd0 : wcnt;

  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      st <= IDLE; sr <= 12'd0; nb <= 5'd0; pc <= 4'd0; wcnt <= 8'd0;
      half <= 1'b0; pacc <= 1'b0; perr <= 1'b0; ferr <= 1'b0; first <= 1'b1; tail <= 1'b0; more <= 1'b0;
      dout <= 1'b1; bstb <= 1'b0; ev0 <= 1'b0; ev1 <= 1'b0; tx_take <= 1'b0;
      ptick <= 1'b0; pctl <= 1'b0; we0_q <= 1'b0;
    end else begin
      we0_q <= cfg_we && cfg_addr == 4'd0;
      ptick <= sin[1]; pctl <= sin[2];
      tx_take <= 1'b0; bstb <= 1'b0; ev0 <= 1'b0; ev1 <= rx_lost;
      wcnt <= wc;

      case (s)
        PRE: if (tick) begin
          if (dir) dout <= preval;
          pc <= pc + 4'd1;
          if (!dir && din != preval) begin st <= IDLE; pc <= 4'd0; end      // false start
          else st <= pc + 4'd1 == npre ? DATA : PRE;
        end else st <= PRE;
        DATA: begin
          st <= DATA;
          if (tick) begin
            half <= hb && !half;
            if (dir) dout <= tx_bit;
            if (reload) begin sr <= tx_word; tx_take <= tx_valid; end
            if (samp) begin
              bstb <= 1'b1;
              nb   <= nb + 5'd1;
              pacc <= pacc ^ (dir ? tx_bit : din);
              if (!dir) sr <= sr_rx;
              if (word_end) begin st <= par ? PAR : SUF; pc <= 4'd0; end
            end
          end
        end
        PAR: if (tick) begin
          half <= hb && !half;
          if (dir) dout <= pbit;
          if (samp) begin perr <= perr_n; st <= SUF; pc <= 4'd0; end
        end
        SUF: if (tick) begin dout <= sufval; ferr <= ferr_n; pc <= pc + 4'd1; end
        default: if (tick || !tail) begin dout <= sufval; tail <= 1'b0; end
      endcase

      more <= (tx_next || tx_go) && (start == 2'd1 || start == 2'd2) && tx_stale;
      if (tx_go && start_ev && !tx_valid && !tx_stale) ev1 <= 1'b1;     // nothing to send
      if (tx_load) begin sr <= tx_word; tx_take <= 1'b1; end
      if (rx_din) first <= 1'b1;

      if (!dir) dout <= sufval;

      // a frame starts or ends: everything that belongs to one frame is cleared
      if (tx_load || done || (!dir && st == IDLE && start_ev) || rx_din) begin
        nb <= 5'd0; pc <= 4'd0; half <= 1'b0; pacc <= 1'b0; perr <= 1'b0; ferr <= 1'b0;
      end
      if (done) begin
        first <= dir && first;
        ev0   <= wc == nw;
        wcnt  <= wc == nw ? 8'd0 : wc + 8'd1;
        if (!dir) ev1 <= perr_n || ferr_n || rx_lost;
        tail  <= 1'b1;
        st    <= !dir && start != 2'd3 ? st_first : IDLE;
      end
      if (tx_load) st <= st_first;
      if (!dir && st == IDLE && start_ev) begin first <= 1'b1; st <= st_first; end
      if (rx_din && (npre == 4'd0 || din == preval)) begin
        pc <= 4'd1;
        st <= npre > 4'd1 ? PRE : DATA;
      end

      if (dead || aborted || restart) begin             // back to idle at once
        st <= IDLE; dout <= sufval; tail <= 1'b0; more <= 1'b0; bstb <= 1'b0; tx_take <= 1'b0; ev0 <= 1'b0;
        ev1 <= dead && !aborted;
        nb <= 5'd0; pc <= 4'd0; half <= 1'b0; pacc <= 1'b0; perr <= 1'b0; ferr <= 1'b0; wcnt <= 8'd0;
        if (!dir && start != 2'd0) first <= 1'b1;
      end
      if (restart) begin first <= 1'b1; ptick <= 1'b0; pctl <= 1'b0; ev1 <= 1'b0; end
    end

  assign sout = {st != IDLE, bstb, dout};
  assign ev   = {ev1, ev0};
endmodule
