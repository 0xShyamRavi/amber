// Action decode: splits a fired rule's action word into register, FIFO, command and event strobes.
module tia_adec (
  input             fire,
  input      [19:0] act_a,
  input      [7:0]  act_b,
  output     [3:0]  aop,        // ALU op (0 when not firing)
  output            use_imm,
  output     [2:0]  dst,
  output     [3:0]  src,
  output     [7:0]  imm,
  output     [31:0] pop, push, cmd, evclr,
  output            setf, clrf,
  output     [2:0]  fbit,
  output            setctx,
  output     [4:0]  ctxv
);
  wire [2:0] bop = act_b[7:5];
  wire [4:0] tg  = act_b[4:0];
  wire [31:0] oh = 32'd1 << tg;
  assign aop     = fire ? act_a[18:15] : 4'd0;
  assign use_imm = act_a[19];
  assign dst     = act_a[14:12];
  assign src     = act_a[11:8];
  assign imm     = act_a[7:0];
  assign pop     = (fire && bop == 3'd1) ? oh : 32'd0;
  assign push    = (fire && bop == 3'd2) ? oh : 32'd0;
  assign cmd     = (fire && bop == 3'd3) ? oh : 32'd0;
  assign evclr   = (fire && bop == 3'd6) ? oh : 32'd0;
  assign setf    = fire && bop == 3'd4;
  assign clrf    = fire && bop == 3'd5;
  assign fbit    = tg[2:0];
  assign setctx  = fire && bop == 3'd7;
  assign ctxv    = tg;
endmodule
