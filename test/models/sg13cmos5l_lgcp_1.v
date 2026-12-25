// Behavioural model of the IHP clock-gating cell for the testbenches (ICG = 1): low-phase enable
// latch, GCLK = CLK & latched GATE (liberty state_function "CLK * int_GATE").
module sg13cmos5l_lgcp_1 (output GCLK, input CLK, input GATE);
  reg l;
  always @* if (!CLK) l = GATE;
  assign GCLK = CLK & l;
endmodule
