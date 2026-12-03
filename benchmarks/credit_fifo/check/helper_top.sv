// Check-only: full design wired as in rtl/top.sv, plus the helper H asserted.
module helper_top #(parameter int DEPTH=4, LAT=2, W=8) (input logic clk, rst, want, out_ready);
  localparam int CW = $clog2(DEPTH+1);
  logic valid, pop, credit_ret, ov; logic [W-1:0] data, od;
  logic [CW-1:0] credits, count; logic [LAT-1:0] pipe;
  credit_src      #(.DEPTH(DEPTH), .W(W)) u_src (.clk, .rst, .want, .credit_ret, .valid, .data, .dbg_credits(credits));
  credit_fifo     #(.DEPTH(DEPTH), .W(W)) u_fifo (.clk, .rst, .in_valid(valid), .in_data(data), .out_ready,
                                                  .out_valid(ov), .out_data(od), .pop, .dbg_count(count));
  credit_ret_pipe #(.LAT(LAT)) u_ret (.clk, .rst, .pop, .credit_ret, .dbg_pipe(pipe));
  // H: credits are conserved = free credits + occupied slots + credits in flight
  always_comb if (!rst) assert (32'(credits) + 32'(count) + $countones(pipe) == DEPTH);
endmodule
