# BH on the small benchmarks

`civ.helper_flow` on the small cases. Same prompt, schema and validation for every model.

| `--model` | Backend |
|---|---|
| `claude-opus-5-5` | Claude CLI (`civ.claude_provider`) |
| `moonshotai/kimi-k2.5` | OpenRouter (`civ.openrouter_provider`, needs `OPENROUTER_API_KEY`) |
| `deepseek/deepseek-v4.1-flash` | OpenRouter |
| `fixture` | no model; oracle helper, to test the Jasper pipeline |

| Case | Role | Jasper alone (300 s) |
|---|---|---|
| `sync_fifo_data_AW4/6/8` | hard | gives up |
| `credit_fifo_order_DEPTH16_LAT2` | moderate | ~10 s |
| `credit_fifo_order_DEPTH64_LAT4` | hard | gives up |
| `sync_fifo_AW6` | control | ~8 s |

- `cases/` (`make_cases.py`): size baked in, target assertion only; budgets 60 s per phase, 120 s final, 8 engine jobs. Initial proof keeps the framework's 5 s.
- `fixtures/`: oracle helpers. Never in a prompt.

## Run

From `benchmarks/small`, with `CIV_WORKSPACE_ROOT` pointing at a directory holding `cadencerc`:

```
python3 flows/run_bh.py --model fixture --out runs/fixture
python3 flows/run_bh.py --model claude-opus-5-5 --draws 3 --out runs/opus
python3 flows/run_bh.py --model moonshotai/kimi-k2.5 --draws 3 --out runs/kimi \
    --response-format prompt_only --provider-order "Amazon Bedrock"
python3 flows/summarize.py runs/*/results.jsonl
```

Finished jobs are skipped on rerun.

## Helper modes and replay

- `--helper-mode independent` (default): each candidate helper proved alone.
- `--helper-mode assume_proven`: earlier-round helpers are re-proved and registered first.
- `--helper-mode joint`: if a round leaves helpers undetermined, also prove the conjunction of the admitted and undetermined ones as `h_joint_<round>`.
- `--replay-from runs/<model>`: no model calls; reuse stored answers while the request matches (ids and VCD dates ignored). A changed SST trace is replayed and marked `trace_changed`; `--strict-replay` stops instead.

```
python3 flows/run_bh.py --model claude-opus-5-5 --draws 3 --helper-mode joint \
    --replay-from runs/opus --out runs/opus-joint
```
