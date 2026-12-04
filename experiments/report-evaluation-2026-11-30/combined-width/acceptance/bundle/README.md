# Portable BH/M2 global case bundle

This bundle runs the measured fresh-companion BH/M2 controller as **one fresh from-zero case** under one 900 s clock.
- **Server:** a **clean Git checkout** on the shared EDA workspace.
- **Client:** the Claude CLI.
- **Dependencies:** everything it executes is in this directory. It imports nothing from the research notes or old worktrees, and only the Python standard library is needed on the client.

| Path | What it is |
|---|---|
| `frozen/` | The 21 historical runtime files and 7 historical offline route tests, kept in their original relative hierarchy. `sources.lock.json` records the sha256 of each research source when the bundle was built; six of the files here no longer match those records. Where a dated folder of `experiments/` holds a copy of the same file, the two are identical. The files contain no site paths: the site root and the claude client come from the config or the site settings (`experiments/README.md`). Legacy default names inside them (old pins, areas) are inactive; every active value comes from the config. |
| `portable.py` | Client entry: `check`, `stage`, `preflight`, `run`, `attrib`. |
| `server/` | `portcfg.py` (the one config), `lcpc.py` and `bgpc.py` (config-driven wrappers around the unchanged historical server tools), `attrib.py` (zero-Jasper width attribution). |
| `tests/test_portable.py` | Config rules. Shared, true-fork, refused and fail-closed routes. Only config-derived paths. S2/S8 widths. Rebinding of the staged wrappers. |
| `smoke.py` | Zero-cost clean-room smoke. |
| `MANIFEST.json` | sha256 of every file; checked by every `portable.py` command. |

## Policy

The controller's own policy is unchanged:
- **Batch 1:** P0 → SST2 → one fresh tool-free Opus 5.5 high H turn (≤ 2 H) → hard witness gate → 60 s direct screens → 60 s retry.
- **Child batch:** one SST3 child batch, resuming the case session.
- **Fork:** a symmetric BH/M2 fork happens only on a naturally pending eligible H.
  - Each pending H gets one grant of A + 20 s. BH continues it directly at A; M2 runs the natural Q=H loop with its first query at A.
  - Each branch's final may use only shared certificates plus its own.
  - With no natural pending H, there is one SHARED final.
- **Final and clock:** connected final at L = min(300, ⌊remaining − 25⌋); 900 s case, 650 s learning.
- **Request and target:** stock `strengthen` request. The target is pinned natively by case (SW → PC, SRAI → RD, …).

**Engine jobs:** 2 at every stage. `h_proof_jobs: 8` widens **only** the root and child direct-H screens. It is fail-closed on each init record and each direct receipt, and `attrib` re-verifies it from Jasper's own readback.

## Config (one file; the same keys as the future local bundle)

`fp`, `host`, `worktree` (relative to `fp`, a clean checkout of `commit`), `commit` (40-hex), `peer` (absolute local clean checkout of the same commit), `server_area` (relative to `fp`; this run's own directory), `claude` (absolute local CLI path), `h_proof_jobs` (int 2 or 8). See `config.example.json`.
- **Paths:** paths may contain spaces. Every server path is `fp/worktree`, `fp/server_area/tools` or `fp/server_area/<cell>`. Remote shell words are shlex-quoted, and file copies use scp's SFTP mode (`-s`).
- **One area per configuration:** use a separate `server_area` **and** a separate `--outputs` for each configuration, for example S2 and S8. The staged `portable.json` binds one configuration.
- **Server requirements:** the workspace must already provide `cadencerc` and `references/cill-exp` (at a61258b). The worktree is used only to run code; outputs never go inside it.

## Commands (shown with the pin 0edcca71adaeff5c4da0318c8eaef92ba72911c5)

```sh
B=/absolute/path/to/this/bundle;  OUT=/absolute/local/outputs/sw-s2;  CFG=/absolute/local/sw-s2.json
FP=$CIV_SITE_ROOT
python3 -I -B "$B/smoke.py"                                              # zero cost, local

# server: an isolated clean worktree of the pin in the shared EDA repository (no edits, no outputs inside it)
ssh -o BatchMode=yes eda-1 "git -C '$FP/<shared repo>' worktree add --detach '$FP/worktrees/portable-run-0edcca7' 0edcca71adaeff5c4da0318c8eaef92ba72911c5 && git -C '$FP/worktrees/portable-run-0edcca7' status --porcelain"
# client: a clean local checkout of the same commit as `peer`; then write $CFG from config.example.json

python3 -I -B "$B/portable.py" check     --config "$CFG" --outputs "$OUT"   # local: manifest, config, resolved paths
python3 -I -B "$B/portable.py" stage     --config "$CFG" --outputs "$OUT"   # copies tools; sha256 on both ends
python3 -I -B "$B/portable.py" preflight --config "$CFG" --outputs "$OUT"   # zero Jasper, zero model (below)
python3 -I -B "$B/portable.py" run       --config "$CFG" --outputs "$OUT" --case sw --cell sw-s2-1
python3 -I -B "$B/portable.py" attrib    --config "$CFG" --outputs "$OUT" --cell sw-s2-1
```

**`preflight`** creates only an empty `fp/server_area/preflight-<utc>`. It runs:
- the frozen preflight: staged-tool sha256, SST-depth probe, HEAD equals `commit` and the tree is clean, peer `src/` and `prompts/` equal the server's, the capability probe;
- a width-feature probe (`H_PROOF_JOBS` / `DIRECT_JOBS` contain `h_proof_jobs`);
- both staged wrappers' own `--help`. This is the session-free historical CLI, so it imports the whole server tool chain on the checkout under `portable.json`.

**`run`** is one preregistered draw: it never reruns, and an existing local or server cell refuses.
- **Local record:** `OUT/cells/<cell>/` (`cell.json`, telemetry, model artifacts, final/audit JSON).
- **Server cell:** `fp/server_area/<cell>`. Native runs are under `fp/artifacts/runs`, managed by the runner's shared ten-call gate.
- **Expected cost:** at most about 900 + (900 − F) s wall on a true fork, where F is the shared prefix; otherwise about 900 s. About 8–16 Jasper calls, one at a time. One or two H turns plus at most four C turns (M2 fork only) of Opus 5.5 high, about 1–4 min each.

**`attrib`** is zero Jasper. Its result is valid only if `ok` is true: every non-screen run at 2, the direct screens at the configured width, the native readback at 8, and re-derived direct records.

**Outcomes** are stochastic. A clean checkout runs the same stages and a fresh draw; it does not reproduce a recorded result.
