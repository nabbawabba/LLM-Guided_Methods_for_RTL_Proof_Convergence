# Combined-helper test (no models)

Opus's helpers from one run per case, checked in Jasper two ways:
`*__conj.tcl` proves them combined into one assertion; `*__mem_long.tcl` proves the memory
helper alone with the others registered, with a 600 s limit.

```
bash conj/run_conj.sh     # results in conj/results/
```
