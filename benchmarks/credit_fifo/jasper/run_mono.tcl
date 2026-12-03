# Config "Monolithic": full design, no helpers, no contracts.
# Run from the jasper/ folder:   jg run_mono.tcl
# Check the +define+ and -parameter flags against `help analyze` / `help elaborate`
# in your Jasper version.

clear -all
analyze -sv12 +define+JASPER_FV \
  ../rtl/credit_src.sv ../rtl/credit_fifo.sv ../rtl/credit_ret_pipe.sv ../rtl/top.sv
elaborate -top top -parameter DEPTH 16 -parameter LAT 2

clock clk
reset rst

set_prove_time_limit 600s
prove -all
report
