# Jasper calibration for the small benchmarks

A first Jasper pass, run directly rather than through the framework. It answers:

| Script | Question |
|---|---|
| `b0_<size>` | How hard is the target for Jasper alone at each size? (want: a size where it is slow or undetermined) |
| `h_<size>` | With the hand-written helper (proved first, then registered with `assert -set_helper`, as the framework's helper flow does), is the target proved, and how much faster? |
| `cut_<instance>` | With that instance cut (`stopat`), is the target still proved (a cheap cut) or is there a counterexample (a contract is needed)? |
| `inventory` | Jasper's own report of each cut instance's ports, widths, parameters and registers (the data for the framework's boundary records) |

The `h_` scripts use the oracle answers. They are for us; nothing here goes into an LLM prompt.

## Run

```bash
cd benchmarks/small
bash calibration/run_calibration.sh               # everything; 300 s per proof, 8 engine jobs
```

- Jasper setup: the script loads `calibration/cadencerc` (one line, the EE144 Jasper path) when `jg` is not already on PATH. Edit that file if the install moves.
- Options: `CALIB_LIMIT=600` (seconds per proof), `CALIB_JOBS=4` (engine jobs), or one benchmark only (`bash calibration/run_calibration.sh sync_fifo`).
- Worst case is a few hours, if many proofs hit the limit. Start it inside `tmux` or with `nohup` so it survives a dropped connection.
- Output: `calibration/results/<bench>/<script>/` (`events.jsonl`, `jg.log`, `wall_seconds`), a table in `calibration/results/summary.txt`, and `calibration/results.tar.gz` to send back.
