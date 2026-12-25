// Action execution: register file, ALU and action decode for all slots.
module tia_act #(
  parameter SLOTS = 4,
  parameter W = 8,
  parameter PART = 0
) (
  input                   clk, rst_n,
  input  [SLOTS-1:0]      fire,
  input  [SLOTS*20-1:0]   act_a,
  input  [SLOTS*8-1:0]    act_b,
  input  [8*W-1:0]        ext,          // external sources (shared by all slots)
  output [SLOTS*8*W-1:0]  regs,
  output [SLOTS*8-1:0]    flags,
  output [SLOTS*W-1:0]    push_data,
  output [SLOTS*32-1:0]   pop, push, cmd, evclr,
  output [SLOTS-1:0]      setctx,
  output [SLOTS*5-1:0]    ctxv
);
  genvar s;
  generate
    if (PART == 1) begin : g_rf_only
      // register file alone: write/read controls straight from the inputs
      wire [SLOTS*W-1:0] qa, qb;
      wire [SLOTS*3-1:0] wa, ra, rb;
      wire [SLOTS*W-1:0] wd;
      for (s = 0; s < SLOTS; s = s + 1) begin : g_c
        assign wa[s*3 +: 3] = act_a[s*20 + 12 +: 3];
        assign ra[s*3 +: 3] = act_a[s*20 + 12 +: 3];
        assign rb[s*3 +: 3] = act_a[s*20 + 8 +: 3];
        assign wd[s*W +: W] = ext[s*W +: W];
      end
      tia_rf #(.SLOTS(SLOTS), .W(W)) u_rf (.clk(clk), .we(fire), .waddr(wa), .wdata(wd),
        .ra(ra), .rb(rb), .qa(qa), .qb(qb), .regs(regs));
      assign push_data = qa ^ qb;
      assign pop = 0; assign push = 0; assign cmd = 0; assign evclr = 0;
      assign setctx = 0; assign ctxv = 0;
      assign flags = 0;
    end else if (PART == 2) begin : g_alu_only
      // one ALU, operands from the inputs (registered at the output to time it)
      wire [W-1:0] y;
      wire         wr;
      tia_alu #(.W(W)) u_alu (.op(act_a[18:15]), .a(ext[0 +: W]),
        .b(act_a[19] ? {{(W-8){1'b0}}, act_a[7:0]} : ext[W +: W]), .y(y), .wr(wr));
      reg [W-1:0] yq;
      always @(posedge clk) yq <= wr ? y : 0;
      assign push_data = {{(SLOTS*W-W){1'b0}}, yq};
      assign regs = 0;
      assign pop = 0; assign push = 0; assign cmd = 0; assign evclr = 0;
      assign setctx = 0; assign ctxv = 0;
      assign flags = 0;
    end else if (PART == 3) begin : g_dec_only
      wire [3:0] aop; wire ui; wire [2:0] dst, fb; wire [3:0] src; wire [7:0] imm;
      wire sf, cf;
      tia_adec u_dec (.fire(fire[0]), .act_a(act_a[19:0]), .act_b(act_b[7:0]), .aop(aop),
        .use_imm(ui), .dst(dst), .src(src), .imm(imm), .pop(pop[31:0]), .push(push[31:0]),
        .cmd(cmd[31:0]), .evclr(evclr[31:0]), .setf(sf), .clrf(cf), .fbit(fb),
        .setctx(setctx[0]), .ctxv(ctxv[4:0]));
      assign push_data = {{(SLOTS*W-20){1'b0}}, aop, ui, dst, src, imm} ;
      assign flags = {{(SLOTS*8-5){1'b0}}, fb, cf, sf};
      assign regs = 0;
      if (SLOTS > 1) begin : g_z
        assign pop[SLOTS*32-1:32] = 0; assign push[SLOTS*32-1:32] = 0;
        assign cmd[SLOTS*32-1:32] = 0; assign evclr[SLOTS*32-1:32] = 0;
        assign setctx[SLOTS-1:1] = 0; assign ctxv[SLOTS*5-1:5] = 0;
      end
    end else begin : g_full
      wire [SLOTS*W-1:0] qa, qb, y;
      wire [SLOTS*3-1:0] wa, ra, rb;
      wire [SLOTS-1:0]   we;
      tia_rf #(.SLOTS(SLOTS), .W(W)) u_rf (.clk(clk), .we(we), .waddr(wa), .wdata(y),
        .ra(ra), .rb(rb), .qa(qa), .qb(qb), .regs(regs));
      for (s = 0; s < SLOTS; s = s + 1) begin : g_s
        wire [3:0] aop; wire ui; wire [2:0] dst, fb; wire [3:0] src; wire [7:0] imm;
        wire sf, cf, wr;
        tia_adec u_dec (.fire(fire[s]), .act_a(act_a[s*20 +: 20]), .act_b(act_b[s*8 +: 8]),
          .aop(aop), .use_imm(ui), .dst(dst), .src(src), .imm(imm),
          .pop(pop[s*32 +: 32]), .push(push[s*32 +: 32]), .cmd(cmd[s*32 +: 32]),
          .evclr(evclr[s*32 +: 32]), .setf(sf), .clrf(cf), .fbit(fb),
          .setctx(setctx[s]), .ctxv(ctxv[s*5 +: 5]));
        assign wa[s*3 +: 3] = dst;
        assign ra[s*3 +: 3] = dst;
        assign rb[s*3 +: 3] = src[2:0];
        wire [W-1:0] b = ui ? {{(W-8){1'b0}}, imm}
                            : (src[3] ? ext[src[2:0]*W +: W] : qb[s*W +: W]);
        tia_alu #(.W(W)) u_alu (.op(aop), .a(qa[s*W +: W]), .b(b), .y(y[s*W +: W]), .wr(wr));
        assign we[s] = wr;
        assign push_data[s*W +: W] = y[s*W +: W];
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
