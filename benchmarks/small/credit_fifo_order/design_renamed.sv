module m0 #(
  parameter int p0 = 16,
  parameter int p1     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         s0,
  input  logic         s1,
  output logic         s2,
  output logic [p1-1:0] s3
);
  localparam int p2 = $clog2(p0 + 1);

  logic [p2-1:0] s4;
  logic [p1-1:0]  s5;

  assign s2 = s0 && (s4 != '0);
  assign s3  = s5;

  always_ff @(posedge clk) begin
    if (rst) begin
      s4 <= p2'(p0);
      s5     <= '0;
    end else begin
      s4 <= s4 - p2'(s2) + p2'(s1);
      if (s2) s5 <= s5 + 1'b1;
    end
  end
endmodule

module m1 #(
  parameter int p0 = 16,
  parameter int p1     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         s6,
  input  logic [p1-1:0] s7,
  input  logic         s8,
  output logic         s9,
  output logic [p1-1:0] s10,
  output logic         s11
);
  localparam int p2 = $clog2(p0 + 1);
  localparam int p3 = (p0 > 1) ? $clog2(p0) : 1;
  localparam logic [p2-1:0] p4 = p0;

  logic [p1-1:0]  s12 [p0];
  logic [p3-1:0] s13, s14;
  logic [p2-1:0] s15;

  assign s9 = (s15 != '0);
  assign s10  = s12[s14];
  assign s11       = s9 && s8;

  always_ff @(posedge clk) begin
    if (rst) begin
      s13  <= '0;
      s14  <= '0;
      s15 <= '0;
    end else begin
      if (s6) begin
        s12[s13] <= s7;
        s13      <= s13 + 1'b1;
      end
      if (s11) s14 <= s14 + 1'b1;
      s15 <= s15 + p2'(s6) - p2'(s11);
    end
  end

  a0: assert property (@(posedge clk) disable iff (rst) s6 |-> (s15 < p4));
endmodule

module m2 #(
  parameter int p5 = 2
) (
  input  logic clk,
  input  logic rst,
  input  logic s11,
  output logic s1
);
  logic [p5-1:0] s16;

  assign s1 = s16[p5-1];

  if (p5 == 1) begin : g0
    always_ff @(posedge clk) s16 <= rst ? 1'b0 : s11;
  end else begin : g1
    always_ff @(posedge clk) s16 <= rst ? '0 : {s16[p5-2:0], s11};
  end
endmodule

module m3 #(
  parameter int p0 = 16,
  parameter int p5   = 2,
  parameter int p1     = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         s0,
  input  logic         s8,
  output logic         s9,
  output logic [p1-1:0] s10
);
  logic         s2, s11, s1;
  logic [p1-1:0] s3;

  m0 #(.p0(p0), .p1(p1)) u0 (
    .clk, .rst, .s0, .s1, .s2, .s3);

  m1 #(.p0(p0), .p1(p1)) u1 (
    .clk, .rst, .s6(s2), .s7(s3), .s8,
    .s9, .s10, .s11);

  m2 #(.p5(p5)) u2 (
    .clk, .rst, .s11, .s1);

  logic [p1-1:0] s17;

  always_ff @(posedge clk) begin
    if (rst)      s17 <= '0;
    else if (s11) s17 <= s17 + 1'b1;
  end

  a1: assert property (@(posedge clk) disable iff (rst) s9 |-> (s10 == s17));
endmodule
