// R6: control block.
//
// - Reset synchroniser: rst_n (TT pin, asynchronous) -> asserted asynchronously, released after
//   two clocks (rst_sync_n drives every block's reset).
// - CTRL register (config word 0; reset value 0x100): [0] run (TIA start, level -> one start pulse on
//   0->1), [1] soft reset (self-clearing, 4 clocks; also clears run), [2] global halt request, [3] clear
//   flags (pulse, decoded at the top level), [7:4] per-slot halt requests, [8] write guard, [9] pins
//   enable (0: every uio is an input and uo_out[6:0] are 0).
// - Halt / ack (D-QUIESCE): halt_req to the TIA = global | per-slot (registered once);
//   quiesced = every requested slot has acked (registered once). The host polls status, or takes
//   IRQ source 0 (quiesced rising).
// - Config write guard: cfg_we_in -> cfg_we_out. With the guard on, a write that is not allowed is
//   dropped and sets the sticky error bit:
//     always allowed         CTRL, the pool's transaction strobes (0x8F0-0x8F3), TIA words 0x200-0x58F
//     quiesced + global halt rule memory (0x000-0x0FF)
//     quiesced               everything else
// - IRQ sources for the host SPI (pending/mask live there): {GPIO event, pair codec event,
//   pool full, TIA event overflow, guard error, cmd doorbell, any slot acked, quiesced}.
// - Status word (read-back): {pins enable, error, quiesced, halt_ack, halt_req, ctrl[8:0]}.
// halt-to-ack latency = 1 (request register) + the TIA's own ack latency (1 clock when the slot is
// not reloading; until its window reload finishes otherwise) + 1 (quiesced register).
module amber_ctrl #(
  parameter SLOTS = 4,
  parameter NREG = 33,         // config-write regions (one-hot cfg_we bits), numbered as in amber_cfg
  parameter R_TIA = 0, R_POOL = 6, R_CTRL = 10
) (
  input                  clk, rst_n_pin,
  output                 rst_sync_n,
  input                  ctrl_we,
  input  [15:0]          ctrl_wdata,
  output                 start,
  output [SLOTS-1:0]     halt_req,
  input  [SLOTS-1:0]     halt_ack,
  output reg             quiesced,
  output                 pins_en,
  input  [10:0]          cfg_addr,     // word address that goes with cfg_we_in
  input  [NREG-1:0]      cfg_we_in,
  output [NREG-1:0]      cfg_we_out,
  input                  gp_ev, codec_ev, pool_full, ev_ovf, doorbell,
  output [7:0]           irq_src,
  output [31:0]          status
);
  reg [1:0] rs;
  always @(posedge clk or negedge rst_n_pin) if (!rst_n_pin) rs <= 0; else rs <= {rs[0], 1'b1};
  reg [2:0] sr; // soft reset counter
  reg srst_n;   // registered: never a combinational reset
  always @(posedge clk or negedge rst_n_pin) if (!rst_n_pin) srst_n <= 0; else srst_n <= rs[1] & (sr == 0);
  assign rst_sync_n = srst_n;

  reg [9:0] ctrl;
  reg run_p, err, q_p;
  reg [SLOTS-1:0] hreq, ack_p;
  always @(posedge clk or negedge rst_n_pin)
    if (!rst_n_pin) begin ctrl <= 10'h100; sr <= 0; end
    else if (ctrl_we) begin
      ctrl <= {ctrl_wdata[9:2], 1'b0, ctrl_wdata[0] & ~ctrl_wdata[1]};
      if (ctrl_wdata[1]) sr <= 3'd4;
    end
    else if (sr != 0) sr <= sr - 1;
  // write guard
  reg [NREG-1:0] ok;
  always @* begin
    ok = {NREG{quiesced}};
    ok[R_CTRL] = 1'b1;
    if (cfg_addr[4:2] == 3'b100) ok[R_POOL] = 1'b1;
    if (cfg_addr[10:8] == 3'd0) ok[R_TIA] = quiesced & ctrl[2];
    else if (cfg_addr >= 11'h200 && cfg_addr < 11'h590) ok[R_TIA] = 1'b1;
  end
  wire [NREG-1:0] blocked = ctrl[8] ? cfg_we_in & ~ok : {NREG{1'b0}};
  assign cfg_we_out = cfg_we_in & ~blocked;
  assign pins_en = ctrl[9];
  always @(posedge clk or negedge srst_n)
    if (!srst_n) begin run_p <= 0; hreq <= 0; quiesced <= 0; err <= 0; q_p <= 0; ack_p <= 0; end
    else begin
      run_p <= ctrl[0];
      hreq <= {SLOTS{ctrl[2]}} | ctrl[7:4];
      quiesced <= (hreq != 0) && ((halt_ack & hreq) == hreq);
      q_p <= quiesced;
      ack_p <= halt_ack;
      if (|blocked) err <= 1'b1;
    end
  assign start = ctrl[0] & ~run_p;
  assign halt_req = hreq;
  assign irq_src = {gp_ev, codec_ev, pool_full, ev_ovf, err, doorbell, |(halt_ack & ~ack_p), quiesced & ~q_p};
  assign status = {{(32 - 12 - 2 * SLOTS){1'b0}}, ctrl[9], err, quiesced, halt_ack, hreq, ctrl[8:0]};
endmodule
