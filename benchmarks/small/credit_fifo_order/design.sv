module credit_src #(
  parameter int DEPTH = 16,
  parameter int W     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         want,
  input  logic         credit_ret,
  output logic         valid,
  output logic [W-1:0] data
);
  localparam int CW = $clog2(DEPTH + 1);

  logic [CW-1:0] credits;
  logic [W-1:0]  seq;

  assign valid = want && (credits != '0);
  assign data  = seq;

  always_ff @(posedge clk) begin
    if (rst) begin
      credits <= CW'(DEPTH);
      seq     <= '0;
    end else begin
      credits <= credits - CW'(valid) + CW'(credit_ret);
      if (valid) seq <= seq + 1'b1;
    end
  end
endmodule

module credit_fifo #(
  parameter int DEPTH = 16,
  parameter int W     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         in_valid,
  input  logic [W-1:0] in_data,
  input  logic         out_ready,
  output logic         out_valid,
  output logic [W-1:0] out_data,
  output logic         pop
);
  localparam int CW = $clog2(DEPTH + 1);
  localparam int AW = (DEPTH > 1) ? $clog2(DEPTH) : 1;
  localparam logic [CW-1:0] FULL = DEPTH;

  logic [W-1:0]  mem [DEPTH];
  logic [AW-1:0] wptr, rptr;
  logic [CW-1:0] count;

  assign out_valid = (count != '0);
  assign out_data  = mem[rptr];
  assign pop       = out_valid && out_ready;

  always_ff @(posedge clk) begin
    if (rst) begin
      wptr  <= '0;
      rptr  <= '0;
      count <= '0;
    end else begin
      if (in_valid) begin
        mem[wptr] <= in_data;
        wptr      <= wptr + 1'b1;
      end
      if (pop) rptr <= rptr + 1'b1;
      count <= count + CW'(in_valid) - CW'(pop);
    end
  end

  P: assert property (@(posedge clk) disable iff (rst) in_valid |-> (count < FULL));
endmodule

module credit_ret_pipe #(
  parameter int LAT = 2
) (
  input  logic clk,
  input  logic rst,
  input  logic pop,
  output logic credit_ret
);
  logic [LAT-1:0] pipe;

  assign credit_ret = pipe[LAT-1];

  if (LAT == 1) begin : g_lat1
    always_ff @(posedge clk) pipe <= rst ? 1'b0 : pop;
  end else begin : g_latn
    always_ff @(posedge clk) pipe <= rst ? '0 : {pipe[LAT-2:0], pop};
  end
endmodule

module credit_top #(
  parameter int DEPTH = 16,
  parameter int LAT   = 2,
  parameter int W     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         want,
  input  logic         out_ready,
  output logic         out_valid,
  output logic [W-1:0] out_data
);
  logic         valid, pop, credit_ret;
  logic [W-1:0] data;

  credit_src #(.DEPTH(DEPTH), .W(W)) u_src (
    .clk, .rst, .want, .credit_ret, .valid, .data);

  credit_fifo #(.DEPTH(DEPTH), .W(W)) u_fifo (
    .clk, .rst, .in_valid(valid), .in_data(data), .out_ready,
    .out_valid, .out_data, .pop);

  credit_ret_pipe #(.LAT(LAT)) u_ret (
    .clk, .rst, .pop, .credit_ret);

  logic [W-1:0] expect_q;

  always_ff @(posedge clk) begin
    if (rst)      expect_q <= '0;
    else if (pop) expect_q <= expect_q + 1'b1;
  end

  P_order: assert property (@(posedge clk) disable iff (rst) out_valid |-> (out_data == expect_q));
endmodule
