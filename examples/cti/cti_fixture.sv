module cti_fixture(input logic clk, input logic rst);
  logic [2:0] q;

  always_ff @(posedge clk) begin
    if (rst) begin
      q <= 3'd0;
    end else begin
      case (q)
        3'd0: q <= 3'd1;
        3'd4: q <= 3'd5;
        3'd5: q <= 3'd6;
        3'd6: q <= 3'd7;
        default: q <= 3'd0;
      endcase
    end
  end

  // Reset reaches only 0 and 1. The 4,5,6,7 chain violates induction.
  P: assert property (@(posedge clk) q != 3'd7);
  H: assert property (@(posedge clk) q < 3'd2);
  BAD: assert property (@(posedge clk) q == 3'd0);
endmodule
