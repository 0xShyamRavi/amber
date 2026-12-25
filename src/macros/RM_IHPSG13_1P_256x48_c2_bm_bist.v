// Port-only black box of the IHP 256x48 SRAM macro, for lint and synthesis. Layout, area and timing
// come from the PDK (MACROS in src/config.json); simulation uses test/models/.
/* verilator lint_off DECLFILENAME */
(* blackbox *)
module RM_IHPSG13_1P_256x48_c2_bm_bist (
  input A_CLK, A_MEN, A_WEN, A_REN, A_DLY,
  input [7:0] A_ADDR,
  input [47:0] A_DIN, A_BM,
  output [47:0] A_DOUT,
  input A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
  input [7:0] A_BIST_ADDR,
  input [47:0] A_BIST_DIN, A_BIST_BM
);
endmodule
