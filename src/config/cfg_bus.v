// R3: config bus and address decode, host SPI -> every block's config words.
//
//
// The host SPI gives a 12-bit word address, a 64-bit write word (held until the next word: the
// latch-config hold rule) and a one-clock write strobe. This block registers the strobe as one
// one-hot write enable per region, and registers the low address bits and the write data once,
// shared by every block (each block decodes its own words from the low bits, as op_cfg does).
// PIPE adds register stages on the way out (enable, address and data together), for crossing the
// die: write latency is 1 + PIPE clocks, which the host never sees (writes are posted, and the
// hold rule keeps cfg_wdata stable for many clocks per word).
// Region table: NB regions, region b covers [BASE_b, BASE_b + 2^LSZ_b), BASE aligned to its size.
//   BASES = {BASE_NB-1, ..., BASE_0} (12 bits each), LSZ = {..., LSZ_0} (4 bits each).
// Read-back: NR status words of 64 bits at RBASE + i; rdata is registered (the host SPI samples
// cfg_rdata RLAT = 2 clocks after cfg_re). Region and read-back addresses are word addresses.
module cfg_bus #(
  parameter NB = 4,
  parameter [NB*12-1:0] BASES = {12'hA00, 12'h900, 12'h800, 12'h000},
  parameter [NB*4-1:0]  LSZ   = {4'd4, 4'd4, 4'd7, 4'd11},
  parameter AL = 11,          // low address bits carried on the bus (the largest region's size)
  parameter WD = 64,          // write-data bits carried on the bus (16: operators only; 64: TIA too)
  parameter PIPE = 0,         // extra register stages on the outgoing bus
  parameter NR = 4,
  parameter [11:0] RBASE = 12'h920
) (
  input              clk, rst_n,
  input              h_we, h_re,
  input  [11:0]      h_addr,
  input  [63:0]      h_wdata,
  output [63:0]      h_rdata,
  output [NB-1:0]    we,
  output [AL-1:0]    addr,
  output [WD-1:0]    wdata,
  input  [NR*64-1:0] rd_words
);
  reg [NB-1:0] we0;
  reg [AL-1:0] a0;
  reg [WD-1:0] d0;
  integer b;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin we0 <= 0; a0 <= 0; d0 <= 0; end
    else begin
      for (b = 0; b < NB; b = b + 1)
        we0[b] <= h_we && ((h_addr >> LSZ[b*4 +: 4]) == (BASES[b*12 +: 12] >> LSZ[b*4 +: 4]));
      a0 <= h_addr[AL-1:0];
      d0 <= h_wdata[WD-1:0];
    end
  genvar p;
  generate
    if (PIPE == 0) begin : g_np
      assign we = we0; assign addr = a0; assign wdata = d0;
    end else begin : g_p
      reg [NB+AL+WD-1:0] st [0:PIPE-1];
      for (p = 0; p < PIPE; p = p + 1) begin : g_s
        always @(posedge clk or negedge rst_n)
          if (!rst_n) st[p] <= 0;
          else st[p] <= (p == 0) ? {we0, a0, d0} : st[(p == 0) ? 0 : p - 1];
      end
      assign {we, addr, wdata} = st[PIPE-1];
    end
  endgenerate
  // read-back: one registered mux stage (the address is stable during a read)
  localparam RW = (NR > 1) ? $clog2(NR) : 1;
  reg [63:0] rq;
  wire [11:0] ro = h_addr - RBASE;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) rq <= 0;
    else if (h_re) rq <= (ro < NR) ? rd_words[ro[RW-1:0]*64 +: 64] : 64'd0;
  assign h_rdata = rq;
endmodule
