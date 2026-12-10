# Results

The current numbers are those of the rerun with eight engine jobs in every step:
[report/all8-rerun-2026-12-07/REPORT.md](../report/all8-rerun-2026-12-07/REPORT.md). The sections below summarise the
earlier series, in which four steps of the global helper loop ran with two engine jobs.

## December study: `rf_ram` boundary, 1,800 s, eight engine jobs

The current results are in the [report](../report/REPORT.md) ([short version](../report/REPORT-SHORT.md)). Nine SERV instructions, RD and PC each, 18 properties; 1,800 s per instruction including all learning; three independent draws. M3 learns the contract in parallel with BH's helper rounds and runs the final proof on the cut model.

| Properties proved (of 18), draws 1 / 2 / 3 | B0 | BC | M1 | BH (= M2) | M3 |
|---|---|---|---|---|---|
| | 9 / 10 / 9 | 10 / 10 / 9 | 14 / 14 / 14 | 13 / 15 / 12 | 13 / 15 / 10 of 15 |

M3's third draw has two cells without a result for tool reasons, so it is out of 15.

| Question | Finding | Report section |
|---|---|---|
| What does each method add over the baseline that differs by one thing? | M1 adds ADD and XORI over BC in every draw. M2's cut step triggers in 1 of 47 runs. With the same helpers the final proof on the cut model (M3) is faster than on the full design (BH) in 15 of 18 stored helper sets and never slower in both measurements. | 3 |
| Do more helper rounds help in the same budget? | A third or fourth round can supply the missing fact (BGE is proved for the first time), and delays the final proof from 410–641 s to 849–1,118 s. | 4 |
| How much does the choice of cut matter? | At the deeper `rf_ram_if` cut the contract is not complete after 700–900 s and false counterexamples remain. With a contract learned earlier and re-proved, the deeper cut still proves less (8 and 11 of 18 against 10 and 14). | 5 |
| Do helpers learned on one instruction serve the others? | BH with the helpers of all nine instructions pooled at second 600 proves 16 of 18 in all three draws against 13 / 15 / 12, with 36–41 % less total time. This is a replay on stored runs. | 6 |

How to run each method and experiment, and the collected data: [experiments](../experiments/README.md).
