// R3: the host register map (word addresses, 12 bits; host SPI WRITE/READ ops), for the instance
// counts plus the TIA, GPIO, pair codecs and control block. Every region is aligned to its size.
//
//   region  base   size  block                          words used
//   0       0x000  2048  TIA (decodes its own words):   rules 0x000-0x0FF, pre-select 0x200-0x23F,
//                                                       compare units 0x300-0x307, slot ctx 0x380-0x383,
//                                                       tag-match pre-select 0x400-0x43F, GTM 0x480-0x48F,
//                                                       event modes 0x500
//   1       0x800  128   crossbar selects               c*N + n (C1: 55, C2: 110)
//   2       0x880  64    table FSM table                64
//   3       0x8C0  4     table FSM geometry             1
//   4       0x8C8  8     local input muxes (34 x 8:1)   7
//   5       0x8D0  2     spill row muxes (10 x 8:1)     2
//   6       0x8E0  32    FIFO pool: 0x8F0-0x8F3 commit / drop / release / rewind, 0x8F4 transaction enable
//   7       0x900  8     GPIO pin config: 0-4 (20 x 4 bits), 6 uio output invert, 7 set/clear select
//   8, 9    0x908  1     pair codec 0, 1                1 each
//   10      0x910  1     control (CTRL)                 1
//   -       0x920  8     read-back status (read only)   8: ctrl, TIA, pool, GPIO, timer captures,
//                                                       matcher tags/events, 2 x SerDes words
//   11-32   0xA00  16 each  operators, instance i at 0xA00 + 16 i:
//                       timers 0-5, prescaler 6, SerDes 7-10, run/dur 11-14, glue array 15,
//                       linear 16-18, matchers 19-21 (0xB60-0xFFF free: 74 more instances)
module amber_cfg #(
  parameter WD = 64,
  parameter PIPE = 0
) (
  input              clk, rst_n,
  input              h_we, h_re,
  input  [11:0]      h_addr,
  input  [63:0]      h_wdata,
  output [63:0]      h_rdata,
  output [32:0]      we,
  output [10:0]      addr,
  output [WD-1:0]    wdata,
  input  [8*64-1:0]  rd_words
);
  localparam NOP = 22;
  function [NOP*12-1:0] op_bases; input dummy; integer i; begin
    for (i = 0; i < NOP; i = i + 1) op_bases[i*12 +: 12] = 12'hA00 + 16 * i; end endfunction
  localparam [33*12-1:0] BASES = {op_bases(0), 12'h910, 12'h909, 12'h908, 12'h900, 12'h8E0, 12'h8D0,
                                  12'h8C8, 12'h8C0, 12'h880, 12'h800, 12'h000};
  localparam [33*4-1:0]  LSZ   = {{NOP{4'd4}}, 4'd0, 4'd0, 4'd0, 4'd3, 4'd5, 4'd1, 4'd3, 4'd2, 4'd6, 4'd7, 4'd11};
  cfg_bus #(.NB(33), .BASES(BASES), .LSZ(LSZ), .AL(11), .WD(WD), .PIPE(PIPE), .NR(8), .RBASE(12'h920)) u (
    .clk(clk), .rst_n(rst_n), .h_we(h_we), .h_re(h_re), .h_addr(h_addr), .h_wdata(h_wdata), .h_rdata(h_rdata),
    .we(we), .addr(addr), .wdata(wdata), .rd_words(rd_words));
endmodule
