# Jasper Notes

Fill in as you learn commands during the Week 1 hand proof. These become the
building blocks of `harness/jasper.py`.

## Running

| Task | Command | Notes |
|---|---|---|
| Open GUI with a script | `jg run_mono.tcl` | needs RDP desktop or `ssh -X` |
| Batch (no GUI) | | check `jg -help` |

## Setup commands

| Task | Command | Notes |
|---|---|---|
| Read RTL with a define | `analyze -sv12 +define+JASPER_FV <files>` | confirm flag syntax |
| Set top + parameters | `elaborate -top top -parameter DEPTH 16` | confirm flag syntax |
| Clock / reset | `clock clk` / `reset rst` | |
| Add an assertion from Tcl | `assert -name H {expr}` | |
| Add an assumption from Tcl | `assume -name C {expr}` | |
| Time limit | `set_prove_time_limit 600s` | |

## Proving and results

| Task | Command | Notes |
|---|---|---|
| Prove all | `prove -all` | |
| Prove one | | |
| Bounded check (BMC) only | | needed for Loop 2's filter |
| Get result per property | | |
| Which engine proved it | | |
| Export a trace (cex / CTI) | | format? |
| Get a CTI from induction | | |
| Replay inputs on the full design | | needed for Loop 1 |

## Isolating a module

| Task | Command | Notes |
|---|---|---|
| Elaborate a submodule as top | `elaborate -top credit_fifo` | inputs become free |
| Cut a signal inside the full design | | `stopat`? |

## Baseline results (credit_fifo, monolithic)

| DEPTH | LAT | Result | Time | Engine |
|---|---|---|---|---|
| 4 | 2 | | | |
| 16 | 2 | | | |
| 64 | 2 | | | |
| 256 | 2 | | | |
| 16 | 8 | | | |
