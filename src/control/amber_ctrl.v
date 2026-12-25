// R6: control block.
//
// - Reset synchroniser: rst_n (TT pin, asynchronous) -> asserted asynchronously, released after
//   two clocks (rst_sync_n drives every block's reset).
// - CTRL register (config word 0): [0] run (TIA start, level -> one start pulse on 0->1),
//   [1] soft reset (self-clearing, 4 clocks), [2] global halt request, [7:4] per-slot halt requests,
//   [8] guard: block config writes outside regions TIA when not quiesced (D-QUIESCE enforcement).
// - Halt / ack (D-QUIESCE): halt_req to the TIA = global | per-slot (registered once);
//   quiesced = every requested slot has acked (registered once). The host polls status, or takes
//   IRQ source 0 (quiesced rising).
// - Config write guard: cfg_we_in -> cfg_we_out, dropped (and the sticky error bit set) when the
//   guard is on, the write targets a non-TIA region and the chip is not quiesced.
// - IRQ sources for the host SPI (pending/mask live there): {GPIO event, pair codec event,
//   pool full, TIA event overflow, guard error, cmd doorbell, any slot acked, quiesced}.
// - Status word (read-back): {error, quiesced, halt_ack, halt_req, ctrl}.
// halt-to-ack latency = 1 (request register) + the TIA's own ack latency (1 clock when the slot is
// not reloading; until its window reload finishes otherwise) + 1 (quiesced register).
module amber_ctrl #(
  parameter SLOTS = 4,
  parameter NREG = 8,          // config-write regions guarded (one-hot cfg_we bits)
  parameter [NREG-1:0] FREE = 1 // regions always writable (bit 0: the TIA, it has per-slot halts)
) (
  input                  clk, rst_n_pin,
  output                 rst_sync_n,
  input                  ctrl_we,
  input  [15:0]          ctrl_wdata,
  output                 start,
  output [SLOTS-1:0]     halt_req,
  input  [SLOTS-1:0]     halt_ack,
  output reg             quiesced,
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

  reg [8:0] ctrl;
  reg run_p, err, q_p;
  reg [SLOTS-1:0] hreq, ack_p;
  always @(posedge clk or negedge rst_n_pin)
    if (!rst_n_pin) begin ctrl <= 0; sr <= 0; end
    else if (ctrl_we) begin ctrl <= ctrl_wdata[8:0] & 9'h1fd; if (ctrl_wdata[1]) sr <= 3'd4; end
    else if (sr != 0) sr <= sr - 1;
  always @(posedge clk or negedge srst_n)
    if (!srst_n) begin run_p <= 0; hreq <= 0; quiesced <= 0; err <= 0; q_p <= 0; ack_p <= 0; end
    else begin
      run_p <= ctrl[0];
      hreq <= {SLOTS{ctrl[2]}} | ctrl[7:4];
      quiesced <= (hreq != 0) && ((halt_ack & hreq) == hreq);
      q_p <= quiesced;
      ack_p <= halt_ack;
      if (|(cfg_we_in & ~FREE) && ctrl[8] && !quiesced) err <= 1'b1;
    end
  assign start = ctrl[0] & ~run_p;
  assign halt_req = hreq;
  assign cfg_we_out = (ctrl[8] && !quiesced) ? (cfg_we_in & FREE) : cfg_we_in;
  assign irq_src = {gp_ev, codec_ev, pool_full, ev_ovf, err, doorbell, |(halt_ack & ~ack_p), quiesced & ~q_p};
  assign status = {{(32 - 11 - 2 * SLOTS){1'b0}}, err, quiesced, halt_ack, hreq, ctrl};
endmodule
