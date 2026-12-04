// Reviewed wrappers for the shared Gray native cut lane.
// examples/m2_counter/design.sv is unchanged and is analyzed together with this
// file. The connected design, its retained state and its original assertion are
// instantiated exactly as elaborated in m2_connected.

// Passive first-sample monitor. It latches the original reset expression on the
// original clock, so the initialized sample is the only sample with
// first_sample high. Its output is read only at the host boundary: the
// connected design under verification has no input other than clk, rst and
// step, so this monitor cannot feed it.
module m2_first_sample(input logic clk, rst, output logic first_sample);
  always_ff @(posedge clk) first_sample <= rst;
endmodule

// Cut and replay host. The cut, the exact replay and the conditional retry all
// elaborate this same top, so the monitor is present identically in each.
module m2_cut_host(input logic clk, rst, step, output logic first_sample);
  m2_connected dut(.clk(clk), .rst(rst), .step(step));
  m2_first_sample anchor(.clk(clk), .rst(rst), .first_sample(first_sample));
endmodule

// Provider-group proof wrapper: only the unchanged reviewed providers with the
// same free clk/rst/step and the same connected output net names. No shadow, no
// retained bad, no original assertion, no monitor and no added assumption.
module m2_provider_group(input logic clk, rst, step);
  localparam W = 24;
  wire [W-1:0] binary_count, gray_count;
  m2_binary_provider b(.clk(clk), .rst(rst), .step(step), .count(binary_count));
  m2_gray_provider c(.clk(clk), .rst(rst), .step(step), .count(gray_count));
endmodule
