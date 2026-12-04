# rr_arbiter — oracle (never shown to the LLM)

**Design.** N identical clients (`rr_client`: IDLE → WAIT on `want`, WAIT → BUSY on `gnt`,
BUSY → IDLE on `done`, releasing the arbiter). `rr_arb` grants one waiting client when it is
unlocked, then stays locked until the owner releases. `rr_ptr` holds the round-robin start
position.

**Target.** `P` in the top: at most one client is BUSY (`$onehot0(busy)`).

**Knobs.** `N` clients and `IW` ≥ clog2(N). Defaults 4 / 2.

## Helper that closes P (checked)

For every client i:

```systemverilog
busy[i] |-> (u_arb.locked && u_arb.owner == i)
```

## Why P alone fails induction (checked)

Arbiter unlocked while client 0 is BUSY (satisfies P, unreachable). With `want = done = 0` it
repeats; when another client requests, it is granted and two clients are BUSY.

Note: Yosys's own `sat -tempinduct` reports P as proved at depth 4 on this design, which
contradicts this escape state; the explicit escape check is what `tools/yosys_check.py` relies
on. Worth confirming in Jasper.

## Cuts (`cuts.json`) — expectations, not yet run in Jasper

| Cut | Freed outputs | Contract the consumer needs |
|---|---|---|
| `u_ptr` | `ptr` | none: the grant logic is correct for any start position; fairness is not in P. The "cheap cut" |
| `g_cl[0].u_cl` | `req`, `rel`, `busy` of client 0 | history: `rel` only while BUSY after a grant; `busy` follows the grant |
| `u_arb` | `gnt`, `adv`, `last` | history: grant one-hot, only to a requester, only while no client is BUSY |

The clients are identical, so a contract or helper found for one client should transfer to the
others (symmetry).

## Checked in Yosys (N = 3), `tools/yosys_check.py`

escape state: violation reachable · helper: proved · wrong helper: caught. The renamed variant
passes the same checks.
