// credit_src: producer that may only send while it holds a credit.
// Role in the benchmark: DRIVER of credit_fifo (drives in_valid / in_data).
module credit_src #(
  parameter int DEPTH = 16,
  parameter int W     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         want,        // environment wants to send (free input)
  input  logic         credit_ret,  // one credit returned this cycle
  output logic         valid,
  output logic [W-1:0] data,
  output logic [$clog2(DEPTH+1)-1:0] dbg_credits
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
  assign dbg_credits = credits;
endmodule
