# Cut experiment (no models)

Jasper scripts for BC/M1-style cuts on `sync_fifo_data_AW6` and `credit_fifo_order_DEPTH64_LAT4`:
`bc_*` cut one side, `prov_*` prove contracts on a module, `m_*` helpers on the cut design,
`full_opus` Opus's helpers on the full design.

```
python3 cuts/make_cut_scripts.py   # regenerate scripts/
bash cuts/run_cuts.sh              # results in cuts/results/
```
