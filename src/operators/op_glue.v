// M2 glue cell (array)
// Per cell cfg: lut[15:0] fb dly oreg ensel. Inputs i0..i3 = sin[4c +: 4]. dly: i0 is replaced by
// i0 delayed one step; fb: i3 is replaced by the cell's own previous output (q). The step is every
// clock, or only when i2 is high (ensel; i2 is then a strobe, e.g. a bit strobe). The q and delay
// flops update on a step; out = oreg ? q : lut. FULL = 0: combinational LUT4 only.
module op_glue #(
  parameter NC = 8,
  parameter FULL = 1,
  parameter LOC = 0,             // 1: 2 crossbar inputs per cell (x0 -> i0, x1 -> i2); i1 = previous cell's
                                 //    output, i3 = own registered output
  parameter LATCH = 1,
  parameter OREG = 0             // 1: register the array's outputs. The cells then form a ring over these
                                 //    registers (cell 0's neighbour is the last cell), one clock per cell.
                                 //    0: combinational chain, cell 0's neighbour input is 0
) (
  input             clk, rst_n,
  input             cfg_we,
  input  [3:0]      cfg_addr,
  input  [15:0]     cfg_wdata,
  input  [(LOC ? 2 : 4)*NC-1:0] sin,
  output [NC-1:0]   sout
);
  wire [NC-1:0] so;              // cell outputs before the optional output register
  wire [NC-1:0] nb = OREG ? {sout[NC-2:0], sout[NC-1]} : {so[NC-2:0], 1'b0};   // neighbour inputs
  genvar k;
  generate
    if (OREG) begin : g_or
      reg [NC-1:0] so_q;
      always @(posedge clk or negedge rst_n) if (!rst_n) so_q <= 0; else so_q <= so;
      assign sout = so_q;
    end else begin : g_oc
      assign sout = so;
    end
    for (k = 0; k < NC; k = k + 1) begin : g_c
      localparam CW = FULL ? 20 : 16;
      wire [CW-1:0] c;
      op_cfg #(.CW(CW), .AW(1), .LATCH(LATCH)) u_cfg (.clk(clk), .we(cfg_we && cfg_addr[3:1] == k),
        .addr(cfg_addr[0]), .wdata(cfg_wdata), .q(c));
      wire [3:0] i;
      wire       qown;
      if (LOC) begin : g_loc
        assign i = {qown, sin[2*k + 1], nb[k], sin[2*k]};
      end else begin : g_xb
        assign i = sin[4*k +: 4];
      end
      if (!FULL) begin : g_min
        reg qm;
        always @(posedge clk or negedge rst_n) if (!rst_n) qm <= 0; else qm <= so[k];
        assign qown = qm;
        assign so[k] = c[i];
      end else begin : g_full
        reg q, d0;
        wire fb = c[16], dly = c[17], oreg = c[18], ensel = c[19];
        wire [3:0] x = {fb ? q : i[3], i[2], i[1], dly ? d0 : i[0]};
        wire l = c[x];
        wire step = !ensel || i[2];
        assign qown = q;
        always @(posedge clk or negedge rst_n)
          if (!rst_n) begin q <= 0; d0 <= 0; end
          else if (cfg_we && cfg_addr[3:1] == k) begin q <= 0; d0 <= 0; end   // a config write restarts the cell
          else if (step) begin q <= l; d0 <= i[0]; end
        assign so[k] = oreg ? q : l;
      end
    end
  endgenerate
endmodule
