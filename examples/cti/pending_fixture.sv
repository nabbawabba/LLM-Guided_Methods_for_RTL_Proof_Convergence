module pending_fixture(input logic clk, input logic rst);
  logic [23:0] count;

  always_ff @(posedge clk) begin
    if (rst) count <= '0;
    else count <= count + 1'b1;
  end

  // Deliberately exceeds the bounded engine's fixture budget.
  H_PENDING: assert property (@(posedge clk) count != 24'hffffff);
endmodule
