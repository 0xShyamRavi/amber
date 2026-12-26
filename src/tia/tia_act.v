// Action execution: register file, ALU and action decode for all slots.
//
// Works in the clock after the fire. A pop or move reads its FIFO's head straight from the pool's head
// registers (heads), not through the fabric register, in that same clock.
// Push entry: action A push / move gives its own tag and data; a side push (action B) carries the ALU
// result, or the popped byte when action A is a pop, with the slot number as its tag.
module tia_act #(
  parameter SLOTS = 4,
  parameter W = 8,
  parameter NF = 12
) (
  input                   clk, rst_n,
  input  [SLOTS-1:0]      fire,
  input  [SLOTS*20-1:0]   act_a,
  input  [SLOTS*8-1:0]    act_b,
  input  [8*W-1:0]        ext,          // external sources (shared by all slots)
  input  [NF*12-1:0]      heads,        // head entry of every FIFO: {tag, data}
  output [SLOTS*8*W-1:0]  regs,
  output [SLOTS*8-1:0]    flags,
  output [SLOTS*W-1:0]    push_data,
  output [SLOTS*4-1:0]    push_tag,
  output [SLOTS*16-1:0]   txn,          // per slot {rewind, release, drop, commit}, FIFOs 0-3 each
  output [SLOTS*32-1:0]   pop, push, cmd, evclr,
  output [SLOTS-1:0]      setctx,
  output [SLOTS*5-1:0]    ctxv
);
  wire [191:0] hv = {{(192 - NF*12){1'b0}}, heads};
  genvar s;
  generate
    if (SLOTS > 0) begin : g_full
      wire [SLOTS*W-1:0] qa, qb, wd;
      wire [SLOTS*3-1:0] wa, ra, rb;
      wire [SLOTS-1:0]   we;
      tia_rf #(.SLOTS(SLOTS), .W(W)) u_rf (.clk(clk), .we(we), .waddr(wa), .wdata(wd),
        .ra(ra), .rb(rb), .qa(qa), .qb(qb), .regs(regs));
      for (s = 0; s < SLOTS; s = s + 1) begin : g_s
        wire [3:0] aop; wire ui; wire [2:0] dst, fb; wire [3:0] src; wire [7:0] imm;
        wire sf, cf, wr, a_pop, a_push, a_move;
        wire [3:0] hsel;
        tia_adec u_dec (.fire(fire[s]), .act_a(act_a[s*20 +: 20]), .act_b(act_b[s*8 +: 8]),
          .aop(aop), .use_imm(ui), .dst(dst), .src(src), .imm(imm),
          .a_pop(a_pop), .a_push(a_push), .a_move(a_move), .hsel(hsel), .txn(txn[s*16 +: 16]),
          .pop(pop[s*32 +: 32]), .push(push[s*32 +: 32]), .cmd(cmd[s*32 +: 32]),
          .evclr(evclr[s*32 +: 32]), .setf(sf), .clrf(cf), .fbit(fb),
          .setctx(setctx[s]), .ctxv(ctxv[s*5 +: 5]));
        assign wa[s*3 +: 3] = dst;
        assign ra[s*3 +: 3] = dst;
        assign rb[s*3 +: 3] = src[2:0];
        wire [W-1:0]  b = ui ? {{(W-8){1'b0}}, imm}
                             : (src[3] ? ext[src[2:0]*W +: W] : qb[s*W +: W]);
        wire [W-1:0]  y;
        wire [11:0]   h = hv[hsel*12 +: 12];
        wire [W-1:0]  hd = {{(W-8){1'b0}}, h[7:0]};
        tia_alu #(.W(W)) u_alu (.op(aop), .a(qa[s*W +: W]), .b(b), .y(y), .wr(wr));
        assign we[s] = wr | a_pop;
        assign wd[s*W +: W] = a_pop ? hd : y;
        assign push_data[s*W +: W] = a_push ? b : (a_pop | a_move) ? hd : y;
        assign push_tag[s*4 +: 4]  = a_push ? (ui ? {1'b0, dst} : imm[7:4]) :
                                     a_move ? (dst[0] ? h[11:8] : imm[7:4]) : s;
        reg [7:0] f;
        always @(posedge clk or negedge rst_n)
          if (!rst_n) f <= 8'd0;
          else if (sf) f[fb] <= 1'b1;
          else if (cf) f[fb] <= 1'b0;
        assign flags[s*8 +: 8] = f;
      end
    end
  endgenerate
endmodule
