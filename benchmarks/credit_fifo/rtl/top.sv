// top: full design. want and out_ready are the only free inputs.
//
//   want ──► credit_src ──valid/data──► credit_fifo ──► out (out_ready free)
//                ▲                           │ pop
//                └──── credit_ret_pipe ◄─────┘   (LAT-cycle delay)
module top #(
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
endmodule
