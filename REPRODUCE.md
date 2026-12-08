# Reproducing the small-benchmark experiments

Everything below runs from `benchmarks/small` on an EE144 eda machine. SERV results (B0, BC, BH,
M1, M3) come from the existing SERV flows; see the main README.

## Setup

```
cd benchmarks/small
mkdir -p ~/civ-ws && cp calibration/cadencerc ~/civ-ws/
export CIV_WORKSPACE_ROOT=~/civ-ws
```

- Jasper: `calibration/cadencerc` (sourced automatically when `jg` is not on PATH).
- Opus: `claude` CLI, logged in.
- Kimi, DeepSeek: `export OPENROUTER_API_KEY=...` (an OpenRouter account with credit).
- Open-source checks (optional): `pip install yowasp-yosys pyslang`.
- Unit tests, from the repo root: `PYTHONPATH=src python3 -m unittest discover -s tests`.

Do not edit repository files while a flow is running: the runner fingerprints the repository and
stops a job if anything changes. Run long jobs in `tmux`.

## Experiments

| # | What | Command | Time | Cost | Our results |
|---|---|---|---|---|---|
| 1 | Benchmarks need a helper (Yosys) | `python3 tools/yosys_check.py <bench>` | minutes | – | `README.md` |
| 2 | Jasper alone / oracle helper / cuts | `bash calibration/run_calibration.sh` | hours | – | `results/calibration.txt` |
| 3 | Pipeline check, no model | `python3 flows/run_bh.py --model fixture --out runs/fixture` | < 1 h | – | – |
| 4 | BH, Opus 5.5 | `python3 flows/run_bh.py --model claude-opus-5-5 --draws 3 --out runs/opus` | ~2 h | ~$3.7 | `results/bh_opus.jsonl` |
| 5 | BH, Kimi K2.5 | `python3 flows/run_bh.py --model moonshotai/kimi-k2.5 --draws 3 --out runs/kimi --response-format prompt_only --provider-order "Amazon Bedrock"` | ~1 h | ~$0.2 | `results/bh_kimi.jsonl` |
| 6 | BH, DeepSeek V4.1 Flash | `python3 flows/run_bh.py --model deepseek/deepseek-v4.1-flash --draws 3 --out runs/deepseek` | ~2.5 h | ~$0.4 | `results/bh_deepseek.jsonl` |
| 7 | Replay Opus, earlier helpers assumed | `python3 flows/run_bh.py --model claude-opus-5-5 --draws 3 --helper-mode assume_proven --replay-from runs/opus --out runs/opus-assume` | ~2 h | – | `results/bh_opus_assume_proven.jsonl` |
| 8 | Replay Opus, joint helper check | same as 7 with `--helper-mode joint --out runs/opus-joint` | ~1.5 h | – | `results/bh_opus_joint.jsonl` |
| 9 | Cuts without models | `bash cuts/run_cuts.sh` | ~1 h | – | `results/cuts.txt` |
| 10 | Opus's helpers combined | `bash conj/run_conj.sh` | ~30 min | – | `results/conj.txt` |

Tables: `python3 flows/summarize.py runs/*/results.jsonl` (or `results/bh_*.jsonl`).

Replays (7, 8) need the job folders from run 4 (`runs/opus`), which are not committed. They make
no model calls, and the Opus answers come from those folders.

## Expected results

| Run | Hard cases proved (of 15) | Control (of 3) |
|---|---|---|
| Opus 5.5 | 4 | 3 |
| Kimi K2.5 | 0 | 3 |
| DeepSeek V4.1 Flash | 0 | 3 |
| Opus, assume_proven replay | 4 (3 + 1 diverged) | – |
| Opus, joint replay | 10 | – |

New model runs will not match exactly: models sample differently on each call, and Jasper engine
timing varies. Compare totals, not individual draws. The "target with helper" lines in
`results/cuts.txt` and `results/conj.txt` are not reported (those scripts do not set
`set_proven_directive`); joint mode (run 8) is the reliable measure of the combined helpers.

## What we added

| Path | Contents |
|---|---|
| `benchmarks/small/<bench>/` | six designs, cases, cut lists, oracle helpers (never in a prompt) |
| `benchmarks/small/calibration/` | Jasper scripts for run 2 |
| `benchmarks/small/flows/` | cases, driver and summaries for runs 3–8 |
| `benchmarks/small/cuts/`, `conj/` | runs 9 and 10 |
| `benchmarks/small/results/` | our raw results |
| `src/civ/openrouter_provider.py` | OpenRouter backend (same prompt, schema and validation as Claude) |
| `src/civ/helper_flow.py` | per-case budgets; `assume_proven` and `joint` helper modes |
