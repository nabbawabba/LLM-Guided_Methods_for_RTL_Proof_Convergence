# Isolated target: credit_fifo alone, its inputs (in_valid, in_data, out_ready) free.
# Expected: P_no_overflow fails fast (push DEPTH+1 items in a row). Replaying that
# trace on the full design is infeasible, so Loop 1 would ask for a contract.
#
# Open question to test by hand: no single-cycle formula over the fifo's interface
# rules out this trace, because "free slots" lives in the fifo's own count. A usable
# contract needs history (e.g. a ghost counter of pushes minus pops), or must be
# stated jointly with credit_src's credits. Record what works; this is RQ4.

clear -all
analyze -sv12 +define+JASPER_FV ../rtl/credit_fifo.sv
elaborate -top credit_fifo -parameter DEPTH 16

clock clk
reset rst

set_prove_time_limit 120s
prove -all
report
