// Two timers on one shared prescaler, as T0 and T1 in the chip top.
module timer_top (
  input         clk, rst_n,
  input  [2:0]  we,                 // timer A, timer B, prescaler
  input  [3:0]  addr,
  input  [15:0] wdata,
  input  [1:0]  a_in, b_in,         // {trig, edge}
  input         cap_en,
  input  [1:0]  gone,
  output        tick,
  output [4:0]  a_o, b_o,           // {ev1, ev0, level, trail, lead}
  output [15:0] a_cap, b_cap,
  output [1:0]  cpush, clost,
  output [11:0] a_ent, b_ent
);
  op_presc #(.LATCH(2)) u_p (.clk(clk), .rst_n(rst_n), .cfg_we(we[2]), .cfg_addr(addr), .cfg_wdata(wdata), .tick(tick));
  op_timer #(.CAP(1), .LATCH(2)) a (.clk(clk), .rst_n(rst_n), .cfg_we(we[0]), .cfg_addr(addr), .cfg_wdata(wdata), .tick(tick),
    .sin(a_in), .sout(a_o[2:0]), .ev(a_o[4:3]), .cap(a_cap), .cap_en(cap_en), .cap_gone(gone[0]), .cap_push(cpush[0]),
    .cap_entry(a_ent), .cap_lost(clost[0]));
  op_timer #(.CAP(1), .LATCH(2)) b (.clk(clk), .rst_n(rst_n), .cfg_we(we[1]), .cfg_addr(addr), .cfg_wdata(wdata), .tick(tick),
    .sin(b_in), .sout(b_o[2:0]), .ev(b_o[4:3]), .cap(b_cap), .cap_en(cap_en), .cap_gone(gone[1]), .cap_push(cpush[1]),
    .cap_entry(b_ent), .cap_lost(clost[1]));
`ifdef DUMP
  initial begin $dumpfile(`DUMP); $dumpvars(0, timer_top); end
`endif
endmodule
