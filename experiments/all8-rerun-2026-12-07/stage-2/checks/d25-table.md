### Draw 25 (all-8)

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 477 | 507 | 477 | 477 |
| ADD | PC | 1,509 | 504 | 660 | 665 |
| XORI | RD | 457 | 513 | 457 | 457 |
| XORI | PC | 1,452 | 503 | 658 | 662 |
| SRAI | RD | 596 | 642 | 596 | 596 |
| SRAI | PC | 1,462 | 505 | 660 | 666 |
| JALR | RD | — | **522** | **675** | **679** |
| JALR | PC | 259 | 259 | 259 | 259 |
| SW | RD | 69 | 69 | 69 | 69 |
| SW | PC | 424 | 424 | 424 | 424 |
| BGE | RD | — | — | — | **1,026** |
| BGE | PC | — | — | — | **1,026** |
| ANDI | RD | 607 | 505 | 661 | 666 |
| ANDI | PC | 1,185 | 503 | 659 | 663 |
| SB | RD | 69 | 69 | 69 | 69 |
| SB | PC | 411 | 411 | 411 | 411 |
| SLT | RD | 67 | 67 | 67 | 67 |
| SLT | PC | 400 | 400 | 400 | 400 |
| **Proved (of 18)** | | 15 | 16 | 16 | 18 |
| **Total time of the nine instructions (s)** | | 10,444 | 5,724 | 6,349 | 5,598 |

- BH-S T = 450 — BH-S T = 450 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S T = 600 — BH-S T = 600 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S+ (C, T = 600) — s2c-d25-add: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d25-xori: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d25-srai: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d25-jalr: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d25-bge: end retry:closed; credits {'pc': 'retry', 'rd': 'retry'}
- BH-S+ (C, T = 600) — s2c-d25-andi: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}

