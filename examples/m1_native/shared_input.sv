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
    logic [1:0] q;
    wire q_high = q[1];
    always_ff @(posedge clk) begin
        if (rst)
            q <= 2'd0;
        else begin
            case (q)
                2'd0: q <= 2'd1;
                2'd2: q <= 2'd3;
                default: q <= 2'd0;
            endcase
        end
    end

    provider left_provider(shared, left);
    provider right_provider(shared ^ (q == 2'd3), right);

    LEFT_MODEL: assert property (@(posedge clk) disable iff (rst)
        left == shared);
    RIGHT_MODEL: assert property (@(posedge clk) disable iff (rst)
        right == shared);
    PAIR: assert property (@(posedge clk) disable iff (rst)
        left == right);
    FALSE_PAIR: assert property (@(posedge clk) disable iff (rst)
        !right);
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
