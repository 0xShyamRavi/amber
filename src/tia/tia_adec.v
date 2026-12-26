// Action decode for one slot: splits a fired rule's action word into register, FIFO, transaction,
// command and event strobes.
//
// Action A: op[4:0] | dst[2:0] | src[3:0] | imm[7:0]; op[4] = immediate form.
//   op[3:0]  0 nop, 1-8 ALU (tia_alu)
//   9   pop   F = imm[3:0]: reg[dst] <- head data of F, pop F
//   10  push  register form  F = imm[3:0], tag = imm[7:4], data = operand b
//             immediate form F = src, tag = {0, dst}, data = imm
//   11  move  Fd = imm[3:0], Fs = src: head data of Fs -> Fd, pop Fs; tag = imm[7:4], or the source
//             entry's own tag when dst[0] = 1
//   12  txn   F = imm[1:0] (FIFOs 0-3); dst[1:0]: 0 commit, 1 drop, 2 release, 3 rewind
//   13  cmd   command line imm[4:0]
//   14  pin   p = imm[3:0]: command line p (imm[4] = 1, set) or 15 + p (imm[4] = 0, clear)
//   15  reserved, does nothing
// Action B: op[2:0] | target[4:0]: 1 pop, 2 push, 3 cmd, 4 set flag, 5 clear flag, 6 clear event,
//   7 unused (setctx output).
module tia_adec (
  input             fire,
  input      [19:0] act_a,
  input      [7:0]  act_b,
  output     [3:0]  aop,        // op[3:0] of action A (0 when not firing)
  output            use_imm,
  output     [2:0]  dst,
  output     [3:0]  src,
  output     [7:0]  imm,
  output            a_pop, a_push, a_move,   // action A is a pop / push / move
  output     [3:0]  hsel,       // FIFO whose head a pop or move reads
  output     [15:0] txn,        // {rewind, release, drop, commit}, one bit per FIFO 0-3 each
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

  assign a_pop   = aop == 4'd9;
  assign a_push  = aop == 4'd10;
  assign a_move  = aop == 4'd11;
  assign hsel    = act_a[16] ? src : imm[3:0];      // op 11 (move): src, op 9 (pop): imm
  wire [3:0]  fpush = (a_push && use_imm) ? src : imm[3:0];
  wire [4:0]  line  = (aop[0] || imm[4]) ? {imm[4] & aop[0], imm[3:0]} : {1'b0, imm[3:0]} + 5'd15;
  wire [15:0] a_popv  = (a_pop || a_move)  ? 16'd1 << hsel  : 16'd0;
  wire [15:0] a_pushv = (a_push || a_move) ? 16'd1 << fpush : 16'd0;
  wire [31:0] a_cmdv  = (aop == 4'd13 || aop == 4'd14) ? 32'd1 << line : 32'd0;
  assign txn     = (aop == 4'd12) ? 16'd1 << {dst[1:0], imm[1:0]} : 16'd0;

  assign pop     = ((fire && bop == 3'd1) ? oh : 32'd0) | {16'd0, a_popv};
  assign push    = ((fire && bop == 3'd2) ? oh : 32'd0) | {16'd0, a_pushv};
  assign cmd     = ((fire && bop == 3'd3) ? oh : 32'd0) | a_cmdv;
  assign evclr   = (fire && bop == 3'd6) ? oh : 32'd0;
  assign setf    = fire && bop == 3'd4;
  assign clrf    = fire && bop == 3'd5;
  assign fbit    = tg[2:0];
  assign setctx  = fire && bop == 3'd7;
  assign ctxv    = tg;
endmodule
