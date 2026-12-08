module rr_ptr #(
  parameter int N  = 4,
  parameter int IW = 2
) (
  input  logic          clk,
  input  logic          rst,
  input  logic          adv,
  input  logic [IW-1:0] last,
  output logic [IW-1:0] ptr
);
  localparam logic [IW-1:0] LAST_IDX = N - 1;

  always_ff @(posedge clk) begin
    if (rst)      ptr <= '0;
    else if (adv) ptr <= (last == LAST_IDX) ? '0 : last + 1'b1;
  end
endmodule

module rr_arb #(
  parameter int N  = 4,
  parameter int IW = 2
) (
  input  logic          clk,
  input  logic          rst,
  input  logic [N-1:0]  req,
  input  logic [N-1:0]  rel,
  input  logic [IW-1:0] ptr,
  output logic [N-1:0]  gnt,
  output logic          adv,
  output logic [IW-1:0] last
);
  logic          locked;
  logic [IW-1:0] owner;
  logic          found;
  logic [IW-1:0] pick;

  always_comb begin
    found = 1'b0;
    pick  = '0;
    for (int k = 0; k < N; k++) begin
      int j;
      j = int'(ptr) + k;
      if (j >= N) j = j - N;
      if (j >= N) j = j - N;
      if (!found && req[j]) begin
        found = 1'b1;
        pick  = j[IW-1:0];
      end
    end
  end

  assign adv  = !locked && found;
  assign last = pick;

  always_comb begin
    gnt = '0;
    if (adv) gnt[pick] = 1'b1;
  end

  always_ff @(posedge clk) begin
    if (rst) begin
      locked <= 1'b0;
      owner  <= '0;
    end else if (adv) begin
      locked <= 1'b1;
      owner  <= pick;
    end else if (locked && rel[owner]) begin
      locked <= 1'b0;
    end
  end
endmodule

module rr_client (
  input  logic clk,
  input  logic rst,
  input  logic want,
  input  logic done,
  input  logic gnt,
  output logic req,
  output logic rel,
  output logic busy
);
  typedef enum logic [1:0] {IDLE, WAIT, BUSY} state_t;
  state_t st;

  assign req  = (st == WAIT);
  assign busy = (st == BUSY);
  assign rel  = busy && done;

  always_ff @(posedge clk) begin
    if (rst) st <= IDLE;
    else case (st)
      IDLE: if (want) st <= WAIT;
      WAIT: if (gnt)  st <= BUSY;
      BUSY: if (done) st <= IDLE;
      default:        st <= IDLE;
    endcase
  end
endmodule

module rr_top #(
  parameter int N  = 4,
  parameter int IW = 2
) (
  input  logic         clk,
  input  logic         rst,
  input  logic [N-1:0] want,
  input  logic [N-1:0] done,
  output logic [N-1:0] busy
);
  logic [N-1:0]  req, rel, gnt;
  logic [IW-1:0] ptr, last;
  logic          adv;

  rr_ptr #(.N(N), .IW(IW)) u_ptr (.clk, .rst, .adv, .last, .ptr);
  rr_arb #(.N(N), .IW(IW)) u_arb (.clk, .rst, .req, .rel, .ptr, .gnt, .adv, .last);

  for (genvar i = 0; i < N; i++) begin : g_cl
    rr_client u_cl (
      .clk, .rst, .want(want[i]), .done(done[i]), .gnt(gnt[i]),
      .req(req[i]), .rel(rel[i]), .busy(busy[i]));
  end

  P: assert property (@(posedge clk) disable iff (rst) $onehot0(busy));
endmodule
