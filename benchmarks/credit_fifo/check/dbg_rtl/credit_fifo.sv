// credit_fifo: the TARGET module. The property P is written here.
// It has no backpressure on its input: correctness relies on the producer
// never sending more items than there are free slots (the credit protocol).
module credit_fifo #(
  parameter int DEPTH = 16,   // power of two
  parameter int W     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         in_valid,
  input  logic [W-1:0] in_data,
  input  logic         out_ready,  // consumer ready (free input)
  output logic         out_valid,
  output logic [W-1:0] out_data,
  output logic         pop, output logic [$clog2(DEPTH+1)-1:0] dbg_count         // fires once per item leaving -> credit
);
  localparam int CW = $clog2(DEPTH + 1);
  localparam int AW = (DEPTH > 1) ? $clog2(DEPTH) : 1;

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

`ifdef JASPER_FV
  // P: the FIFO never receives an item while it is full (no overflow).
  P_no_overflow: assert property (@(posedge clk) disable iff (rst)
    in_valid |-> (count < CW'(DEPTH)));
`endif
`ifdef YOSYS_CHECK
  // Same P as an immediate assertion, for the open-source sanity check only.
  always_comb if (!rst) assert (!in_valid || (count < CW'(DEPTH)));
`endif
  assign dbg_count = count;
endmodule
