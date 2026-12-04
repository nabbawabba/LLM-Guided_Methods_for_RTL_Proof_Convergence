// Fixed split of gray_counter_fixture with the same 24-bit state updates.
module m2_binary_provider(input logic clk, rst, step, output logic [23:0] count);
  always_ff @(posedge clk) begin
    if (rst) count <= '0;
    else if (step) count <= count + 1'b1;
  end
endmodule

module m2_gray_provider(input logic clk, rst, step, output logic [23:0] count);
  localparam W = 24;
  logic [W-1:0] flip_mask;
  logic lower_one_seen;

  always_comb begin
    flip_mask = '0;
    lower_one_seen = 1'b0;
    if (!(^count)) begin
      flip_mask[0] = 1'b1;
    end else begin
      for (int bit_index = 1; bit_index < W; bit_index++) begin
        flip_mask[bit_index] = count[bit_index-1] && !lower_one_seen;
        lower_one_seen |= count[bit_index-1];
      end
      if (!lower_one_seen)
        flip_mask[W-1] = 1'b1;
    end
  end

  always_ff @(posedge clk) begin
    if (rst) count <= '0;
    else if (step) count <= count ^ flip_mask;
  end
endmodule

// Passive observer driven only by boundary signals.
module m2_shadow(input logic clk, rst, step, output logic [23:0] count);
  always_ff @(posedge clk) begin
    if (rst) count <= '0;
    else if (step) count <= count + 1'b1;
  end
endmodule

module m2_connected(input logic clk, rst, step);
  localparam W = 24;
  wire [W-1:0] binary_count, gray_count, shadow_count;
  logic bad;
  m2_binary_provider b(.clk(clk), .rst(rst), .step(step), .count(binary_count));
  m2_gray_provider c(.clk(clk), .rst(rst), .step(step), .count(gray_count));
  m2_shadow s(.clk(clk), .rst(rst), .step(step), .count(shadow_count));

  always_ff @(posedge clk) begin
    if (rst) bad <= 1'b0;
    else bad <= step && (gray_count == {1'b1, {(W-1){1'b0}}}) && (binary_count != '1);
  end

  P: assert property (@(posedge clk) !bad);
endmodule

module m2_binary_check(input logic clk, rst, step);
  wire [23:0] binary_count, shadow_count;
  m2_binary_provider b(.clk(clk), .rst(rst), .step(step), .count(binary_count));
  m2_shadow s(.clk(clk), .rst(rst), .step(step), .count(shadow_count));
endmodule

module m2_gray_check(input logic clk, rst, step);
  wire [23:0] gray_count, shadow_count;
  m2_gray_provider c(.clk(clk), .rst(rst), .step(step), .count(gray_count));
  m2_shadow s(.clk(clk), .rst(rst), .step(step), .count(shadow_count));
endmodule

// Free vectors. The driver imports only the two discharged guarantees.
module m2_abstract_bridge(
  input logic clk,
  input logic [23:0] binary_count, gray_count, shadow_count
);
endmodule
