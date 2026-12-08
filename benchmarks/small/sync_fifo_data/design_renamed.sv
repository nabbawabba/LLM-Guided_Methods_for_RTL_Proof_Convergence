module m0 #(
  parameter int p0 = 4
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        s0,
  input  logic [p0:0] s1,
  output logic [p0:0] s2,
  output logic        s3,
  output logic        s4
);
  assign s3 = (s2[p0] != s1[p0]) && (s2[p0-1:0] == s1[p0-1:0]);
  assign s4  = s0 && !s3;

  always_ff @(posedge clk) begin
    if (rst)      s2 <= '0;
    else if (s4) s2 <= s2 + 1'b1;
  end
endmodule

module m1 #(
  parameter int p0 = 4
) (
  input  logic        clk,
  input  logic        rst,
  input  logic        s5,
  input  logic [p0:0] s2,
  output logic [p0:0] s1,
  output logic        s6,
  output logic        s7
);
  assign s6 = (s2 == s1);
  assign s7   = s5 && !s6;

  always_ff @(posedge clk) begin
    if (rst)      s1 <= '0;
    else if (s7) s1 <= s1 + 1'b1;
  end
endmodule

module m2 #(
  parameter int p0 = 4,
  parameter int p1  = 8
) (
  input  logic          clk,
  input  logic          s4,
  input  logic [p0-1:0] s8,
  input  logic [p1-1:0]  s9,
  input  logic [p0-1:0] s10,
  output logic [p1-1:0]  s11
);
  logic [p1-1:0] s12 [2**p0];

  assign s11 = s12[s10];

  always_ff @(posedge clk) begin
    if (s4) s12[s8] <= s9;
  end
endmodule

module m3 #(
  parameter int p0 = 4,
  parameter int p1  = 8
) (
  input  logic         clk,
  input  logic         rst,
  input  logic         s0,
  input  logic         s5,
  input  logic [p1-1:0] s9,
  input  logic         s13,
  output logic [p1-1:0] s11,
  output logic         s3,
  output logic         s6
);
  localparam logic [p0+1:0] p2 = 2**p0;

  logic [p0:0] s2, s1;
  logic        s4, s7;
  logic [p0+1:0] s14;

  m0  #(.p0(p0)) u0 (.clk, .rst, .s0, .s1, .s2, .s3, .s4);
  m1  #(.p0(p0)) u1 (.clk, .rst, .s5, .s2, .s1, .s6, .s7);
  m2 #(.p0(p0), .p1(p1)) u2 (
    .clk, .s4, .s8(s2[p0-1:0]), .s9, .s10(s1[p0-1:0]), .s11);

  always_ff @(posedge clk) begin
    if (rst) s14 <= '0;
    else     s14 <= s14 + (p0+2)'(s4) - (p0+2)'(s7);
  end

  logic          s15;
  logic [p1-1:0]  s16;
  logic [p0:0]   s17;
  logic          s18, s19;

  assign s18 = s4 && s13 && !s15;
  assign s19   = s7 && s15 && (s17 == '0);

  always_ff @(posedge clk) begin
    if (rst) begin
      s15 <= 1'b0;
      s16    <= '0;
      s17    <= '0;
    end else if (s18) begin
      s15 <= 1'b1;
      s16    <= s9;
      s17    <= s14[p0:0] - (p0+1)'(s7);
    end else if (s15 && s7) begin
      if (s17 == '0) s15 <= 1'b0;
      else             s17    <= s17 - 1'b1;
    end
  end

  a0: assert property (@(posedge clk) disable iff (rst)
    (s14 <= p2) && (s3 == (s14 == p2)) && (s6 == (s14 == '0)));

  a1: assert property (@(posedge clk) disable iff (rst) s19 |-> (s11 == s16));
endmodule
