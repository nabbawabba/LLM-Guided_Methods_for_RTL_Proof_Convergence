// Hand-written capability fixture, with no sequential or hidden input state.
module mh_b(input logic clk, u, output logic x);
  assign x = u;
endmodule

module mh_c(input logic clk, v, output logic y);
  assign y = v;
endmodule

module mh_shared(input logic clk, u);
  wire x, y;
  mh_b b(.clk(clk), .u(u), .x(x));
  mh_c c(.clk(clk), .v(u), .y(y));

  original_p: assert property (@(posedge clk) !(x && !y));
  connected_h: assert property (@(posedge clk) x == y);
  alignment: assert property (@(posedge clk)
      x == b.x && y == c.y && b.u == u && c.v == u);
endmodule

module mh_independent(input logic clk, u, v);
  wire x, y;
  mh_b b(.clk(clk), .u(u), .x(x));
  mh_c c(.clk(clk), .v(v), .y(y));

  original_p: assert property (@(posedge clk) !(x && !y));
  connected_h: assert property (@(posedge clk) x == y);
  alignment: assert property (@(posedge clk)
      x == b.x && y == c.y && b.u == u && c.v == v);
endmodule

// All ports are otherwise free. The Tcl driver adds only the mapped guarantees
// and, for the shared template, the separately proved equal-input relation.
module mh_bridge(input logic clk, u, v, x, y);
  bridge_h: assert property (@(posedge clk) x == y);
endmodule
