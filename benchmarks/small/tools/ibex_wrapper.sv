module ibex_pf_top (
  input  logic        clk_i,
  input  logic        rst_ni,
  input  logic        req_i,
  input  logic        branch_i,
  input  logic [31:0] addr_i,
  input  logic        ready_i,
  input  logic        cheriot_force_uc_i,
  input  logic        instr_gnt_i,
  input  logic [31:0] instr_rdata_i,
  input  logic        instr_err_i,
  input  logic        instr_rvalid_i,
  output logic        valid_o,
  output logic [31:0] rdata_o,
  output logic [31:0] addr_o,
  output logic        err_o,
  output logic        err_plus2_o,
  output logic        instr_req_o,
  output logic [31:0] instr_addr_o,
  output logic        busy_o
);
  logic [2:0] pending;

  ibex_prefetch_buffer #(.ResetAll(1'b0)) u_pf (
    .clk_i, .rst_ni, .req_i, .branch_i, .addr_i, .ready_i,
    .valid_o, .rdata_o, .addr_o, .err_o, .err_plus2_o, .cheriot_force_uc_i,
    .instr_req_o, .instr_gnt_i, .instr_addr_o, .instr_rdata_i, .instr_err_i, .instr_rvalid_i,
    .busy_o);

  always_ff @(posedge clk_i or negedge rst_ni) begin
    if (!rst_ni) pending <= '0;
    else         pending <= pending + 3'(instr_req_o && instr_gnt_i) - 3'(instr_rvalid_i);
  end

  E_gnt:    assume property (@(posedge clk_i) disable iff (!rst_ni) instr_gnt_i |-> instr_req_o);
  E_rvalid: assume property (@(posedge clk_i) disable iff (!rst_ni) instr_rvalid_i |-> (pending != '0));
endmodule
