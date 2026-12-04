module m0 #(
  parameter int unsigned p0 = 2,
  parameter bit          p1 = 1'b0
) (
  input  logic                clk_i,
  input  logic                rst_ni,

  input  logic                s0,
  output logic [p0-1:0] s1,

  input  logic                s2,
  input  logic [31:0]         s3,
  input  logic [31:0]         s4,
  input  logic                s5,

  input  logic                s6,

  output logic                s7,
  input  logic                s8,
  output logic [31:0]         s9,
  output logic [31:0]         s10,
  output logic                s11,
  output logic                s12
);

  localparam int unsigned p2 = p0+1;

  logic [p2-1:0] [31:0]  s13,   s14;
  logic [p2-1:0]         s15,     s16;
  logic [p2-1:0]         s17,   s18;
  logic [p2-1:0]         s19;
  logic [p2-1:0]         s20, s21;
  logic [p2-1:0]         s22;

  logic                     s23;
  logic             [31:0]  s24, s25;
  logic                     s26,   s27, s28;
  logic                     s29, s30;

  logic                     s31, s32;

  logic                     s33;
  logic [31:1]              s34;
  logic [31:1]              s35, s36;
  logic                     s37;
  logic                     s38;

  assign s24 = s18[0] ? s14[0] : s4;
  assign s26   = s18[0] ? s16[0]   : s5;
  assign s29 = s18[0] | s2;

  assign s25 = s18[1] ? {s14[1][15:0], s24[31:16]} :
                                        {s4[15:0], s24[31:16]};

  assign s27   = s18[1] ? ((s16[1] & ~s32) | s16[0]) :
                                        ((s18[0] & s16[0]) |
                                         (s5 & (~s18[0] | ~s32)));

  assign s28       = s18[1] ? (s16[1] & ~s16[0]) :
                                        (s5 & s18[0] & ~s16[0]);

  assign s30 = s18[1] ? 1'b1 :
                                        (s18[0] & s2);

  assign s32 = s6 | ((s24[17:16] != 2'b11) & ~s26);
  assign s31   = (s24[ 1: 0] != 2'b11) & ~s26;

  always_comb begin
    if (s9[1]) begin

      s10     = s25;

      s11       = s27;
      s12 = s28;

      if (s32) begin
        s7 = s29;
      end else begin
        s7 = s30;
      end
    end else begin

      s10     = s24;

      s11       = s26;
      s12 = 1'b0;
      s7     = s29;
    end
  end

  assign s37 = s0 | (s8 & s7);

  assign s33 = s36[1] ? s32 :
                                           s31;

  assign s34 = (s36[31:1] +

                            {29'd0,~s33,s33});

  assign s35 = s0 ? s3[31:1] :
                                  s34;

  if (p1) begin : g0
    always_ff @(posedge clk_i or negedge rst_ni) begin
      if (!rst_ni) begin
        s36 <= '0;
      end else if (s37) begin
        s36 <= s35;
      end
    end
  end else begin : g1
    always_ff @(posedge clk_i) begin
      if (s37) begin
        s36 <= s35;
      end
    end
  end

  assign s9      = {s36, 1'b0};

  assign s38 = s3[0];

  assign s1 = s18[p2-1:p2-p0];

  assign s23 = s8 & s7 & (~s31 | s9[1]);

  for (genvar i = 0; i < (p2 - 1); i++) begin : g2

    if (i == 0) begin : g3
      assign s19[i] = ~s18[i];
    end else begin : g4
      assign s19[i] = ~s18[i] & s18[i-1];
    end

    assign s20[i] = (s2 & s19[i]) |
                             s18[i];

    assign s21[i] = s23 ? s20[i+1] : s20[i];

    assign s17[i] = s21[i] & ~s0;

    assign s22[i] = (s20[i+1] & s23) |

                         (s2 & s19[i] & ~s23);

    assign s13[i]  = s18[i+1] ? s14[i+1] : s4;
    assign s15  [i]  = s18[i+1] ? s16  [i+1] : s5;
  end

  assign s19[p2-1] = ~s18[p2-1] & s18[p2-2];
  assign s20     [p2-1] = s18[p2-1] | (s2 & s19[p2-1]);
  assign s21     [p2-1] = s23 ? 1'b0 : s20[p2-1];
  assign s17 [p2-1]          = s21[p2-1] & ~s0;
  assign s22[p2-1]          = s2 & s19[p2-1];
  assign s13 [p2-1]          = s4;
  assign s15   [p2-1]          = s5;

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      s18 <= '0;
    end else begin
      s18 <= s17;
    end
  end

  for (genvar i = 0; i < p2; i++) begin : g5
    if (p1) begin : g6
      always_ff @(posedge clk_i or negedge rst_ni) begin
        if (!rst_ni) begin
          s14[i] <= '0;
          s16[i]   <= '0;
        end else if (s22[i]) begin
          s14[i] <= s13[i];
          s16[i]   <= s15[i];
        end
      end
    end else begin : g7
      always_ff @(posedge clk_i) begin
        if (s22[i]) begin
          s14[i] <= s13[i];
          s16[i]   <= s15[i];
        end
      end
    end
  end

  a0: assert property (@(posedge clk_i) disable iff (!rst_ni) ((s2 && s23) |-> (!s18[p2-1] || s0)));
  a1: assert property (@(posedge clk_i) disable iff (!rst_ni) ((s2) |-> (!s18[p2-1] || s0)));
endmodule

module m1 #(
  parameter bit p1        = 1'b0
) (
  input  logic        clk_i,
  input  logic        rst_ni,

  input  logic        s39,

  input  logic        s40,
  input  logic [31:0] s41,

  input  logic        s42,
  output logic        s43,
  output logic [31:0] s44,
  output logic [31:0] s45,
  output logic        s46,
  output logic        s47,

  input  logic        s6,

  output logic        s48,
  input  logic        s49,
  output logic [31:0] s50,
  input  logic [31:0] s51,
  input  logic        s52,
  input  logic        s53,

  output logic        s1
);

  localparam int unsigned p0  = 2;

  logic                s54, s55;
  logic                s56, s57;
  logic                s58, s59;
  logic [p0-1:0] s60, s61, s62;
  logic [p0-1:0] s63, s64, s65;
  logic [p0-1:0] s66;

  logic [31:0]         s67, s68;
  logic                s69;
  logic [31:0]         s70, s71;
  logic                s72;
  logic [31:0]         s73, s74;

  logic                s75;
  logic [31:0]         s76;
  logic                s77;
  logic                s78;
  logic [p0-1:0] s79;

  assign s1 = (|s62) | s48;

  assign s78 = s40;

  for (genvar i = 0; i < p0; i++) begin : g8
    assign s66[i] = s62[p0-1-i];
  end

  assign s77 = ~&(s79 | s66);

  m0 #(
    .p0 (p0),
    .p1 (p1)
  ) u0 (
      .clk_i                 ( clk_i              ),
      .rst_ni                ( rst_ni             ),

      .s0               ( s78         ),
      .s1                ( s79          ),

      .s2            ( s75         ),
      .s3             ( s76          ),
      .s4            ( s51      ),
      .s5              ( s52        ),
      .s6    ( s6 ),

      .s7           ( s43            ),
      .s8           ( s42            ),
      .s10           ( s44            ),
      .s9            ( s45             ),
      .s11             ( s46              ),
      .s12       ( s47        )
  );

  assign s54 = s39 & (s77 | s40) &
                         ~s62[p0-1];

  assign s55 = s57 | s54;

  assign s56 = s55 & ~s49;

  assign s58 = s57 & (s40 | s59);

  assign s69 = s54 & ~s57 & ~s49;

  assign s67 = s73;

  if (p1) begin : g9
    always_ff @(posedge clk_i or negedge rst_ni) begin
      if (!rst_ni) begin
        s68 <= '0;
      end else if (s69) begin
        s68 <= s67;
      end
    end
  end else begin : g10
    always_ff @(posedge clk_i) begin
      if (s69) begin
        s68 <= s67;
      end
    end
  end

  assign s72 = s40 | (s54 & ~s57);

  assign s70 = (s40 ? s41 : {s71[31:2], 2'b00}) +

                        {{29{1'b0}},(s54 & ~s57),2'b00};

  if (p1) begin : g11
    always_ff @(posedge clk_i or negedge rst_ni) begin
      if (!rst_ni) begin
        s71 <= '0;
      end else if (s72) begin
        s71 <= s70;
      end
    end
  end else begin : g12
    always_ff @(posedge clk_i) begin
      if (s72) begin
        s71 <= s70;
      end
    end
  end

  assign s73 = s57 ? s68 :
                      s40    ? s41 :
                                    s71;

  assign s74 = {s73[31:2], 2'b00};

  for (genvar i = 0; i < p0; i++) begin : g13

    if (i == 0) begin : g14

      assign s60[i] = (s55 & s49) |
                                      s62[i];

      assign s63[i]    = (s55 & s49 & s58) |
                                      (s40 & s62[i]) |
                                      s65[i];

    end else begin : g15

      assign s60[i] = (s55 & s49 &
                                       s62[i-1]) |
                                      s62[i];
      assign s63[i]    = (s55 & s49 & s58 &
                                       s62[i-1]) |
                                      (s40 & s62[i]) |
                                      s65[i];
    end
  end

  assign s61 = s53 ? {1'b0,s60[p0-1:1]} :
                                                s60;
  assign s64    = s53 ? {1'b0,s63[p0-1:1]} :
                                                s63;

  assign s75 = s53 & ~s65[0];

  assign s76 = s41;

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) begin
      s57          <= 1'b0;
      s59        <= 1'b0;
      s62  <= 'b0;
      s65     <= 'b0;
    end else begin
      s57          <= s56;
      s59        <= s58;
      s62  <= s61;
      s65     <= s64;
    end
  end

  assign s48  = s55;
  assign s50 = s74;

endmodule

module m2 (
  input  logic        clk_i,
  input  logic        rst_ni,
  input  logic        s39,
  input  logic        s40,
  input  logic [31:0] s41,
  input  logic        s42,
  input  logic        s6,
  input  logic        s49,
  input  logic [31:0] s51,
  input  logic        s52,
  input  logic        s53,
  output logic        s43,
  output logic [31:0] s44,
  output logic [31:0] s45,
  output logic        s46,
  output logic        s47,
  output logic        s48,
  output logic [31:0] s50,
  output logic        s1
);
  logic [2:0] s80;

  m1 #(.p1(1'b0)) u1 (
    .clk_i, .rst_ni, .s39, .s40, .s41, .s42,
    .s43, .s44, .s45, .s46, .s47, .s6,
    .s48, .s49, .s50, .s51, .s52, .s53,
    .s1);

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) s80 <= '0;
    else         s80 <= s80 + 3'(s48 && s49) - 3'(s53);
  end

  a2:    assume property (@(posedge clk_i) disable iff (!rst_ni) s49 |-> s48);
  a3: assume property (@(posedge clk_i) disable iff (!rst_ni) s53 |-> (s80 != '0));
endmodule
