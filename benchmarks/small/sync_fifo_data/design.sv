module sf_wr #(
  parameter int AW = 4
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        push,
  input  logic [AW:0] rptr,
  output logic [AW:0] wptr,
  output logic        full,
  output logic        wen
);
  assign full = (wptr[AW] != rptr[AW]) && (wptr[AW-1:0] == rptr[AW-1:0]);
  assign wen  = push && !full;

  always_ff @(posedge clk) begin
    if (rst)      wptr <= '0;
    else if (wen) wptr <= wptr + 1'b1;
  end
endmodule

module sf_rd #(
  parameter int AW = 4
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        pop,
  input  logic [AW:0] wptr,
  output logic [AW:0] rptr,
  output logic        empty,
  output logic        ren
);
  assign empty = (wptr == rptr);
  assign ren   = pop && !empty;

  always_ff @(posedge clk) begin
    if (rst)      rptr <= '0;
    else if (ren) rptr <= rptr + 1'b1;
  end
endmodule

module sf_mem #(
  parameter int AW = 4,
  parameter int W  = 8
) (
  input  logic          clk,
  input  logic          wen,
  input  logic [AW-1:0] waddr,
  input  logic [W-1:0]  wdata,
  input  logic [AW-1:0] raddr,
  output logic [W-1:0]  rdata
);
  logic [W-1:0] mem [2**AW];

  assign rdata = mem[raddr];

  always_ff @(posedge clk) begin
    if (wen) mem[waddr] <= wdata;
  end
endmodule

module sf_top #(
  parameter int AW = 4,
  parameter int W  = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         push,
  input  logic         pop,
  input  logic [W-1:0] wdata,
  input  logic         trk,
  output logic [W-1:0] rdata,
  output logic         full,
  output logic         empty
);
  localparam logic [AW+1:0] DEPTH = 2**AW;

  logic [AW:0] wptr, rptr;
  logic        wen, ren;
  logic [AW+1:0] occ;

  sf_wr  #(.AW(AW)) u_wr (.clk, .rst, .push, .rptr, .wptr, .full, .wen);
  sf_rd  #(.AW(AW)) u_rd (.clk, .rst, .pop, .wptr, .rptr, .empty, .ren);
  sf_mem #(.AW(AW), .W(W)) u_mem (
    .clk, .wen, .waddr(wptr[AW-1:0]), .wdata, .raddr(rptr[AW-1:0]), .rdata);

  always_ff @(posedge clk) begin
    if (rst) occ <= '0;
    else     occ <= occ + (AW+2)'(wen) - (AW+2)'(ren);
  end

  logic          tracking;
  logic [W-1:0]  tdata;
  logic [AW:0]   ahead;
  logic          start, hit;

  assign start = wen && trk && !tracking;
  assign hit   = ren && tracking && (ahead == '0);

  always_ff @(posedge clk) begin
    if (rst) begin
      tracking <= 1'b0;
      tdata    <= '0;
      ahead    <= '0;
    end else if (start) begin
      tracking <= 1'b1;
      tdata    <= wdata;
      ahead    <= occ[AW:0] - (AW+1)'(ren);
    end else if (tracking && ren) begin
      if (ahead == '0) tracking <= 1'b0;
      else             ahead    <= ahead - 1'b1;
    end
  end

  P: assert property (@(posedge clk) disable iff (rst)
    (occ <= DEPTH) && (full == (occ == DEPTH)) && (empty == (occ == '0)));

  P_data: assert property (@(posedge clk) disable iff (rst) hit |-> (rdata == tdata));
endmodule
