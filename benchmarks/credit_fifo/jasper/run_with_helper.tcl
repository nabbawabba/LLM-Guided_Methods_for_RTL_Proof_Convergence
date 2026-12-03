# Config "Helper alone" done by hand: full design + the cross-module helper H.
# H is added from Tcl, so the RTL is never edited (same rule CIll enforces).
# DEPTH in H must match the elaborate parameter.

clear -all
analyze -sv12 +define+JASPER_FV \
  ../rtl/credit_src.sv ../rtl/credit_fifo.sv ../rtl/credit_ret_pipe.sv ../rtl/top.sv
elaborate -top top -parameter DEPTH 16 -parameter LAT 2

clock clk
reset rst

# H: free credits + occupied FIFO slots + credits in flight == DEPTH
assert -name H_credit_conservation \
  {u_src.credits + u_fifo.count + $countones(u_ret.pipe) == 16}

set_prove_time_limit 600s
prove -all
report
