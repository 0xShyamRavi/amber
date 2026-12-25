// AND-OR multiplexer with a one-hot select: o = d[i] for the set sel[i] (0 if none).
// Each output bit is an N-input OR reduction, which Yosys maps as a balanced tree.
module tia_onehot_mux #(
  parameter N = 16,
  parameter W = 8
) (
  input  [N-1:0]   sel,
  input  [N*W-1:0] d,
  output [W-1:0]   o
);
  genvar w, i;
  generate
    for (w = 0; w < W; w = w + 1) begin : g_w
      wire [N-1:0] t;
      for (i = 0; i < N; i = i + 1) begin : g_t
        assign t[i] = d[i*W + w] & sel[i];
      end
      assign o[w] = |t;
    end
  endgenerate
endmodule
