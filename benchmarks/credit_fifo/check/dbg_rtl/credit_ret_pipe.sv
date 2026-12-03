// credit_ret_pipe: delays each pop by LAT cycles before it reaches the
// producer as a returned credit. Role: DRIVER of credit_src.credit_ret.
// LAT is the main difficulty knob: credits "in flight" live here.
module credit_ret_pipe #(
  parameter int LAT = 2       // >= 1
) (
  input  logic clk,
  input  logic rst,
  input  logic pop,
  output logic credit_ret,
  output logic [LAT-1:0] dbg_pipe
);
  logic [LAT-1:0] pipe;

  assign credit_ret = pipe[LAT-1];

  if (LAT == 1) begin : g_lat1
    always_ff @(posedge clk) pipe <= rst ? 1'b0 : pop;
  end else begin : g_latn
    always_ff @(posedge clk) pipe <= rst ? '0 : {pipe[LAT-2:0], pop};
  end
  assign dbg_pipe = pipe;
endmodule
