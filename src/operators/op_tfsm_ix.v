// Low 4 bits of the table index (the entry within a quarter), one copy per quarter.
module op_tfsm_ix (
  input  [1:0] geo,
  input  [4:0] s,
  input  [2:0] code,
  output [3:0] lo
);
  wire [5:0] ix = (geo == 0) ? {s[2:0], code} : (geo == 1) ? {s[3:0], code[1:0]} : {s[4:0], code[0]};
  assign lo = ix[3:0];
endmodule
