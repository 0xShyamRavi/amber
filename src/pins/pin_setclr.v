// Pin set / clear: lets the TIA drive output pins directly with its command lines.
// Each pin has a set/clear flop driven by two fixed command lines, and a config bit that picks
// either the crossbar value or that flop as the pin's output. Clear wins over set.
module pin_setclr #(
  parameter NP = 15,
  parameter LATCH = 2
) (
  input               clk, rst_n,
  input               cfg_we,
  input  [15:0]       cfg_wdata,       // bit p: pin p takes the SR state
  input  [NP-1:0]     set, clr,        // fixed cmd lines
  input  [NP-1:0]     val,             // crossbar value
  output [NP-1:0]     out
);
  wire [NP-1:0] mode;
  tia_store #(.W(NP), .LATCH(LATCH)) u_c (.clk(clk), .en(cfg_we), .d(cfg_wdata[NP-1:0]), .q(mode));
  reg [NP-1:0] sr;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) sr <= 0; else sr <= (sr | set) & ~clr;
  assign out = mode & sr | ~mode & val;
endmodule
