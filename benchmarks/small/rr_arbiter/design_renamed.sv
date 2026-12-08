module m0 #(
  parameter int p0  = 4,
  parameter int p1 = 2
) (
  input  logic          clk,
  input  logic          rst,
  input  logic          s0,
  input  logic [p1-1:0] s1,
  output logic [p1-1:0] s2
);
  localparam logic [p1-1:0] p2 = p0 - 1;

  always_ff @(posedge clk) begin
    if (rst)      s2 <= '0;
    else if (s0) s2 <= (s1 == p2) ? '0 : s1 + 1'b1;
  end
endmodule

module m1 #(
  parameter int p0  = 4,
  parameter int p1 = 2
) (
  input  logic          clk,
  input  logic          rst,
  input  logic [p0-1:0]  s3,
  input  logic [p0-1:0]  s4,
  input  logic [p1-1:0] s2,
  output logic [p0-1:0]  s5,
  output logic          s0,
  output logic [p1-1:0] s1
);
  logic          s6;
  logic [p1-1:0] s7;
  logic          s8;
  logic [p1-1:0] s9;

  always_comb begin
    s8 = 1'b0;
    s9  = '0;
    for (int k = 0; k < p0; k++) begin
      int j;
      j = int'(s2) + k;
      if (j >= p0) j = j - p0;
      if (j >= p0) j = j - p0;
      if (!s8 && s3[j]) begin
        s8 = 1'b1;
        s9  = j[p1-1:0];
      end
    end
  end

  assign s0  = !s6 && s8;
  assign s1 = s9;

  always_comb begin
    s5 = '0;
    if (s0) s5[s9] = 1'b1;
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      s6 <= 1'b0;
      s7  <= '0;
    end else if (s0) begin
      s6 <= 1'b1;
      s7  <= s9;
    end else if (s6 && s4[s7]) begin
      s6 <= 1'b0;
    end
  end
endmodule

module m2 (
  input  logic clk,
  input  logic rst,
  input  logic s10,
  input  logic s11,
  input  logic s5,
  output logic s3,
  output logic s4,
  output logic s12
);
  typedef enum logic [1:0] {e0, e1, e2} t0;
  t0 st;

  assign s3  = (st == e1);
  assign s12 = (st == e2);
  assign s4  = s12 && s11;

  always_ff @(posedge clk) begin
    if (rst) st <= e0;
    else case (st)
      e0: if (s10) st <= e1;
      e1: if (s5)  st <= e2;
      e2: if (s11) st <= e0;
      default:        st <= e0;
    endcase
  end
endmodule

module m3 #(
  parameter int p0  = 4,
  parameter int p1 = 2
) (
  input  logic         clk,
  input  logic         rst,
  input  logic [p0-1:0] s10,
  input  logic [p0-1:0] s11,
  output logic [p0-1:0] s12
);
  logic [p0-1:0]  s3, s4, s5;
  logic [p1-1:0] s2, s1;
  logic          s0;

  m0 #(.p0(p0), .p1(p1)) u0 (.clk, .rst, .s0, .s1, .s2);
  m1 #(.p0(p0), .p1(p1)) u1 (.clk, .rst, .s3, .s4, .s2, .s5, .s0, .s1);

  for (genvar i = 0; i < p0; i++) begin : g0
    m2 u2 (
      .clk, .rst, .s10(s10[i]), .s11(s11[i]), .s5(s5[i]),
      .s3(s3[i]), .s4(s4[i]), .s12(s12[i]));
  end

  a0: assert property (@(posedge clk) disable iff (rst) $onehot0(s12));
endmodule
