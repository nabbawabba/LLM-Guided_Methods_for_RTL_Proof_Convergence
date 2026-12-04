// Reviewed pilot wrappers. hier_toy.sv is analyzed unchanged next to this file;
// no original module is copied, edited or re-declared here.

// Passive first-sample monitor, used only to anchor trace frames. It latches the
// original reset expression on the original clock. It is high at the initialized
// sample, and stays low afterwards only because Jasper holds rst low after its
// reset computation; each replay checks that natively (cover rst unreachable).
// Its output leaves through the host boundary only; the design under
// verification has no input it could drive.
module hier_first_sample(input logic clk, rst, output logic first_sample);
  always_ff @(posedge clk) first_sample <= rst;
endmodule

// Cut and replay host: the unchanged original top plus the passive monitor.
module hier_host(input logic clk, rst, en, output wire first_sample);
  hier_top dut (.clk(clk), .rst(rst), .en(en), .err());
  hier_first_sample anchor (.clk(clk), .rst(rst), .first_sample(first_sample));
endmodule

// Provider wrapper: only the cut instance, under its parent's parameter binding.
module hier_b_provider(input logic clk, rst, en, output wire [1:0] ph);
  hier_phase #(.MOD(3)) b (.clk(clk), .rst(rst), .en(en), .ph(ph));
endmodule
