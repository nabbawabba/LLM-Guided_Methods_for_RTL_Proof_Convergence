module gray_counter_fixture(input logic clk, input logic rst, input logic step);
  localparam W = 24;

  logic [W-1:0] binary_count, gray_count;
  logic [W-1:0] flip_mask;
  logic lower_one_seen;
  logic bad;

  // Reflected Gray-code successor without decoding the counter.
  always_comb begin
    flip_mask = '0;
    lower_one_seen = 1'b0;
    if (!(^gray_count)) begin
      flip_mask[0] = 1'b1;
    end else begin
      for (int bit_index = 1; bit_index < W; bit_index++) begin
        flip_mask[bit_index] = gray_count[bit_index-1] && !lower_one_seen;
        lower_one_seen |= gray_count[bit_index-1];
      end
      if (!lower_one_seen)
        flip_mask[W-1] = 1'b1;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      binary_count <= '0;
      gray_count <= '0;
      bad <= 1'b0;
    end else begin
      bad <= step && (gray_count == {1'b1, {(W-1){1'b0}}}) && (binary_count != '1);
      if (step) begin
        binary_count <= binary_count + 1'b1;
        gray_count <= gray_count ^ flip_mask;
      end
    end
  end

  P: assert property (@(posedge clk) !bad);
endmodule
