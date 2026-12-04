// Hierarchy-only proof pilot: the original design under verification.
// civ.hierarchy_pilot pins these bytes; the full, cut and provider contexts all
// analyze this file unchanged. One clock clk; active-high synchronous reset rst.

// Modulo-MOD phase counter that advances while en is high. The parent binds
// MOD = 3, so the phase stays in {0, 1, 2}; the default MOD = 4 would reach 3.
module hier_phase #(parameter int unsigned MOD = 4) (
  input  logic       clk, rst, en,
  output logic [1:0] ph
);
  always_ff @(posedge clk) begin
    if (rst)
      ph <= 2'h0;
    else if (en)
      ph <= (ph == MOD - 1) ? 2'h0 : ph + 2'h1;
  end
endmodule

// Latches an error once either phase input shows the illegal value 3.
module hier_watch (
  input  logic       clk, rst,
  input  logic [1:0] pb, pc,
  output logic       err
);
  always_ff @(posedge clk) begin
    if (rst)
      err <= 1'b0;
    else if (pb == 2'h3 || pc == 2'h3)
      err <= 1'b1;
  end
endmodule

// b and c share the primary input en, so their phases stay equal.
module hier_top (
  input  logic clk, rst, en,
  output wire  err
);
  wire [1:0] pb, pc;
  hier_phase #(.MOD(3)) b (.clk(clk), .rst(rst), .en(en), .ph(pb));
  hier_phase #(.MOD(3)) c (.clk(clk), .rst(rst), .en(en), .ph(pc));
  hier_watch w (.clk(clk), .rst(rst), .pb(pb), .pc(pc), .err(err));

  // True: an illegal phase is never observed.
  P_TRUE: assert property (@(posedge clk) disable iff (rst) !err);
  // True only through the b/c correlation created by the shared input en.
  P_CORR: assert property (@(posedge clk) disable iff (rst) pb == pc);
  // Genuinely false: phase 0 is observed while en is high, e.g. right after reset.
  P_FALSE: assert property (@(posedge clk) disable iff (rst) !(en && pb == 2'h0));
endmodule
