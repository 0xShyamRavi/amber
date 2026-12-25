// Lowest-index-first priority select, shared by the TIA rule engine.

// Lowest-index-first priority select over N requests, log-depth (Kogge-Stone prefix OR),
// so the select does not become an N-long ripple chain.
module tia_prio #(
  parameter N = 16,
  parameter IW = (N > 1) ? $clog2(N) : 1
) (
  input  [N-1:0]  req,
  output [N-1:0]  gnt,  // one-hot, or zero when no request
  output [IW-1:0] idx,  // index of the granted request (0 when none)
  output          any
);
  localparam L = (N > 1) ? $clog2(N) : 1;
  // p[l*N + i] = OR of req[i - 2^l + 1 .. i]; level L holds OR of req[0..i]
  wire [(L+1)*N-1:0] p;
  assign p[N-1:0] = req;
  genvar l, i, b;
  generate
    for (l = 0; l < L; l = l + 1) begin : g_lvl
      for (i = 0; i < N; i = i + 1) begin : g_bit
        if (i >= (1 << l)) begin : g_or
          assign p[(l+1)*N + i] = p[l*N + i] | p[l*N + i - (1 << l)];
        end else begin : g_pass
          assign p[(l+1)*N + i] = p[l*N + i];
        end
      end
    end
  endgenerate
  wire [N-1:0] below = {p[L*N +: N-1], 1'b0};  // some lower-index request is set
  assign gnt = req & ~below;
  assign any = p[L*N + N-1];
  generate
    for (b = 0; b < IW; b = b + 1) begin : g_idx
      wire [N-1:0] m;
      for (i = 0; i < N; i = i + 1) begin : g_m
        assign m[i] = (((i >> b) & 1) != 0) ? gnt[i] : 1'b0;
      end
      assign idx[b] = |m;
    end
  endgenerate
endmodule
