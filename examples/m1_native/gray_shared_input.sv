module provider(input logic data_i, output logic data_o);
    assign data_o = data_i;
endmodule

module consumer(
    input logic clk, rst, tag, left, right,
    output logic history
);
    always_ff @(posedge clk) begin
        if (rst)
            history <= 1'b0;
        else
            history <= (left | right) ^ tag;
    end
endmodule

module targets(
    input logic clk, rst, tag, left, right, history
);
    wire bad_eq = tag && history && (left != right);
    wire bad_no_both = tag && !history && left && right;

    P_EQ: assert property (@(posedge clk) disable iff (rst)
        !bad_eq);
    P_NO_BOTH: assert property (@(posedge clk) disable iff (rst)
        !bad_no_both);
endmodule

// Provider context includes the common-input wiring from the original top.
// It has no dependency on the retained consumer.
module provider_pair(
    input logic clk, rst, shared,
    output logic left, right
);
    localparam W = 24;

    logic [W-1:0] binary_count, gray_count;
    logic [W-1:0] flip_mask;
    logic lower_one_seen;
    logic bad;
    (* keep *) wire gray_matches_binary = gray_count == (binary_count ^ (binary_count >> 1));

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
        bad <= shared && (gray_count == {1'b1, {(W-1){1'b0}}}) && (binary_count != '1);
        if (shared) begin
          binary_count <= binary_count + 1'b1;
          gray_count <= gray_count ^ flip_mask;
        end
      end
    end

    assign left = shared;
    assign right = shared ^ bad;
endmodule

module connected(
    input logic clk, rst, tag, shared,
    output logic left, right, history, first_sample
);
    provider_pair original_providers(clk, rst, shared, left, right);
    consumer retained(clk, rst, tag, left, right, history);
    targets check_targets(clk, rst, tag, left, right, history);

    // Passive replay observer. High only at the initial post-reset sample.
    always_ff @(posedge clk)
        first_sample <= rst;
endmodule

// The retained logic and targets see independent provider output ports.
// The shared original input has no reader in the retained cone.
module local_cut(
    input logic clk, rst, tag, left, right,
    output logic history
);
    consumer retained(clk, rst, tag, left, right, history);
    targets check_targets(clk, rst, tag, left, right, history);
endmodule

// The retained design is identical. Only a discharged contract is added.
module local_contracted(
    input logic clk, rst, tag, left, right,
    output logic history
);
    local_cut retained_design(clk, rst, tag, left, right, history);
    PROVED_PAIR: assume property (@(posedge clk) disable iff (rst)
        left == right);
endmodule
