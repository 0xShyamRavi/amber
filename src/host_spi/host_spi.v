// E1 (round 2): SPI target host interface, mode 0, SCK/CS/MOSI oversampled by the 60 MHz clock
// (2-flop synchronisers; SCK <= 15 MHz = 4 clocks per bit).
//
// MISO timing: the next bit is driven right after a detected SCK rising edge (not on the falling
// edge): the host samples it a full SCK period later, which leaves the 3-clock synchroniser +
// output latency inside the 4-clock period at 15 MHz. Data is still stable around the rising
// edge, as mode 0 requires.
//
// Frame (engineer's choice): CS low, byte 0 = {op[3:0], x[3:0]}, then op-specific bytes. Bytes are
// MSB first. Read data starts after one turnaround byte.
//   op 1 WRITE   x = addr[11:8]; byte1 = addr[7:0]; byte2 = {5'b0, L-1} (word length 1..8 bytes);
//                then words of L bytes, little-endian; each completed word strobes cfg_we for one
//                clock and holds cfg_wdata until the next word (the latch-config hold rule);
//                the address auto-increments. Register and rule-program writes are both this op
//                (the rule region is a cfg address range).
//   op 2 READ    header as WRITE, one turnaround byte, then words of L bytes from cfg_rdata
//                (cfg_re strobes one clock; cfg_rdata is sampled RLAT clocks later).
//   op 3 PUSH    x = port (0..NPU-1); byte1 = tag (low 4 bits); then data bytes, each pushed with that tag.
//                The entry waits in a holding register until push_ready; a byte that arrives while
//                the holding register is still full sets the port's overflow flag. Ports NPU..NP-1 do
//                not exist: the bytes are ignored and that overflow flag is set. x >= NP: ignored.
//   op 4 POP     x = port; one turnaround byte; then 2 bytes per entry: {valid, 3'b0, tag[3:0]}, data.
//                The pop strobes when the first byte of a valid entry has been sent, so a frame that
//                ends after a data byte loses nothing. x >= NP reads as empty.
//   op 5 STATUS  one turnaround byte; then: irq_pending, irq_mask, not-empty[7:0], full[7:0],
//                overflow[7:0].
//   op 6 IRQCTL  byte1 = mask (written); byte2 = write-1-to-clear pending bits (a source that rises in
//                the same clock stays pending).
// IRQ: pending[i] sets on a rising irq_src[i]; irq = |(pending & mask) (registered). While CS_N is high,
// MISO carries the same value; a frame drives data from its first clock.
module host_spi #(
  parameter NP = 8,            // host-side FIFO ports
  parameter NPU = 4,           // push ports that exist
  parameter RLAT = 2           // cfg read latency (clocks)
) (
  input                 clk, rst_n,
  input                 sck, cs_n, mosi,
  output reg            miso,
  output                miso_oe,
  // config bus
  output reg            cfg_we, cfg_re,
  output reg [11:0]     cfg_addr,
  output reg [63:0]     cfg_wdata,
  input      [63:0]     cfg_rdata,
  // FIFO ports
  output     [NP-1:0]   push,
  output     [11:0]     push_data,
  input      [NP-1:0]   push_ready,
  input      [NP-1:0]   full,
  output reg [NP-1:0]   pop,
  input      [NP*12-1:0] pop_data,
  input      [NP-1:0]   empty,
  // interrupts
  input      [7:0]      irq_src,
  output reg            irq
);
  localparam PW = $clog2(NP);
  // ---------------- synchronisers and edges ----------------
  reg [2:0] sck_s, cs_s;
  reg [1:0] mosi_s;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin sck_s <= 0; cs_s <= 3'b111; mosi_s <= 0; end
    else begin sck_s <= {sck_s[1:0], sck}; cs_s <= {cs_s[1:0], cs_n}; mosi_s <= {mosi_s[0], mosi}; end
  wire active = !cs_s[1];
  wire rise   = active && sck_s[1] && !sck_s[2];
  wire start  = !cs_s[1] && cs_s[2];
  wire bit_in = mosi_s[1];

  // ---------------- byte assembly ----------------
  reg [2:0]  bcnt;
  reg [6:0]  sh;
  reg [7:0]  tx;                    // byte being shifted out
  reg [3:0]  nbyte;                 // bytes received in this frame (saturates at 15)
  reg [3:0]  op, x;
  reg [2:0]  lm1, wb;               // word length - 1, byte index in word
  reg [7:0]  tag;
  reg        ld;                    // drive the MSB of a freshly loaded byte next clock
  wire       byte_done = rise && bcnt == 3'd7;
  wire [7:0] rx = {sh, bit_in};

  // ---------------- IRQ ----------------
  reg [7:0] pend, mask, src_q;
  reg [NP-1:0] ovf;

  // ---------------- push holding register ----------------
  reg          hv;
  reg [PW-1:0] hp;
  reg [11:0]   hd;
  assign push      = hv ? ({{(NP-1){1'b0}}, 1'b1} << hp) : {NP{1'b0}};
  assign push_data = hd;
  wire   h_acc = hv && push_ready[hp];

  // ---------------- read pipeline (cfg read) ----------------
  reg [RLAT:0] rpipe;
  reg [63:0]   rbuf;
  reg [2:0]    popst;               // POP: byte phase within an entry
  wire [11:0]  pe = pop_data[x[PW-1:0]*12 +: 12];
  wire         p_ok = x < NP && !empty[x[PW-1:0]];
  reg [11:0]   pbuf;
  reg          pvalid;

  integer i;
  always @(posedge clk or negedge rst_n)
    if (!rst_n) begin
      bcnt <= 0; sh <= 0; tx <= 0; nbyte <= 0; op <= 0; x <= 0; lm1 <= 0; wb <= 0; tag <= 0;
      miso <= 0; cfg_we <= 0; cfg_re <= 0; cfg_addr <= 0; cfg_wdata <= 0; pop <= 0;
      pend <= 0; mask <= 0; src_q <= 0; irq <= 0; ovf <= 0; hv <= 0; hp <= 0; hd <= 0;
      rpipe <= 0; rbuf <= 0; pbuf <= 0; pvalid <= 0; popst <= 0; ld <= 0;
    end else begin
      cfg_we <= 1'b0; cfg_re <= 1'b0; pop <= 0;
      // IRQ
      src_q <= irq_src;
      pend  <= pend | (irq_src & ~src_q);
      irq   <= |(pend & mask);
      // push handshake
      if (h_acc) hv <= 1'b0;
      // cfg read pipeline
      rpipe <= {rpipe[RLAT-1:0], cfg_re};
      if (rpipe[RLAT]) rbuf <= cfg_rdata;
      if (start) begin bcnt <= 0; nbyte <= 0; tx <= 8'h00; miso <= 1'b0; wb <= 0; popst <= 0; end
      ld <= 1'b0;
      if (ld) begin miso <= tx[7]; tx <= {tx[6:0], 1'b0}; end
      if (rise) begin
        bcnt <= bcnt + 1'b1;
        sh   <= {sh[5:0], bit_in};
        if (!byte_done) begin miso <= tx[7]; tx <= {tx[6:0], 1'b0}; end
      end
      if (byte_done) begin
        if (nbyte != 4'd15) nbyte <= nbyte + 1'b1;
        tx <= 8'h00; ld <= 1'b1;
        if (nbyte == 0) begin
          op <= rx[7:4]; x <= rx[3:0];
          if (rx[7:4] == 4'd1 || rx[7:4] == 4'd2) cfg_addr <= {rx[3:0], 8'h00};
        end else case (op)
          4'd1, 4'd2: begin
            if (nbyte == 1) cfg_addr[7:0] <= rx;
            else if (nbyte == 2) begin
              lm1 <= rx[2:0]; wb <= 0;
              if (op == 4'd2) cfg_re <= 1'b1;                 // first word read during turnaround
            end else if (op == 4'd1) begin
              cfg_wdata[wb*8 +: 8] <= rx;
              if (wb == lm1) begin
                wb <= 0; cfg_we <= 1'b1;
              end else wb <= wb + 1'b1;
            end else begin                                     // READ: shift out rbuf bytes
              tx <= rbuf[wb*8 +: 8];
              if (wb == lm1) begin wb <= 0; cfg_addr <= cfg_addr + 1'b1; cfg_re <= 1'b1; end
              else wb <= wb + 1'b1;
            end
          end
          4'd3: begin
            if (nbyte == 1) tag <= rx;
            else if (x < NPU) begin
              if (hv && !h_acc) ovf[x[PW-1:0]] <= 1'b1;
              else begin hv <= 1'b1; hp <= x[PW-1:0]; hd <= {tag[3:0], rx}; end
            end else if (x < NP) ovf[x[PW-1:0]] <= 1'b1;
          end
          4'd4: begin
            if (popst == 0) begin
              tx <= {p_ok, 3'b000, pe[11:8]};
              pbuf <= pe; pvalid <= p_ok;
              popst <= 1;
            end else begin
              tx <= pbuf[7:0]; popst <= 0;
              if (pvalid) pop[x[PW-1:0]] <= 1'b1;             // the tag byte is out
            end
          end
          4'd5: begin
            case (nbyte)
              4'd1: tx <= pend;
              4'd2: tx <= mask;
              4'd3: tx <= ~empty;
              4'd4: tx <= full;
              4'd5: tx <= ovf;
              default: tx <= 8'h00;
            endcase
          end
          4'd6: begin
            if (nbyte == 1) mask <= rx;
            else if (nbyte == 2) begin pend <= (pend & ~rx) | (irq_src & ~src_q); ovf <= 0; end
          end
          default: ;
        endcase
      end
      // cfg address auto-increment after a write strobe
      if (cfg_we && op == 4'd1) cfg_addr <= cfg_addr + 1'b1;
      // idle: MISO is the interrupt line
      if (!active) miso <= |(pend & mask);
    end
  assign miso_oe = active;
endmodule
