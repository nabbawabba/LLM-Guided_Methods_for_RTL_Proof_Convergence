### Draw 22 (all-8)

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 466 | 520 | 466 | 466 |
| ADD | PC | 1,258 | 517 | 674 | 687 |
| XORI | RD | 318 | 318 | 318 | 318 |
| XORI | PC | — | **520** | **668** | **671** |
| SRAI | RD | 656 | 563 | 835 | 813 |
| SRAI | PC | 885 | 515 | 674 | 680 |
| JALR | RD | — | **539** | **689** | **692** |
| JALR | PC | 500 | 539 | 500 | 500 |
| SW | RD | 69 | 69 | 69 | 69 |
| SW | PC | 867 | 575 | 736 | 733 |
| BGE | RD | — | — | — | **1,030** |
| BGE | PC | — | — | — | **1,030** |
| ANDI | RD | 464 | 514 | 464 | 464 |
| ANDI | PC | 707 | 511 | 676 | 678 |
| SB | RD | 69 | 69 | 69 | 69 |
| SB | PC | 452 | 521 | 452 | 452 |
| SLT | RD | 67 | 67 | 67 | 67 |
| SLT | PC | 380 | 380 | 380 | 380 |
| **Proved (of 18)** | | 14 | 16 | 16 | 18 |
| **Total time of the nine instructions (s)** | | 9,949 | 5,931 | 6,909 | 6,135 |

- BH-S T = 450 — BH-S T = 450 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S T = 600 — BH-S T = 600 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S+ (C, T = 600) — s2c-d22-add: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d22-xori: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d22-srai: end closed_during_learning; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d22-jalr: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d22-sw: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d22-bge: end retry:closed; credits {'pc': 'retry', 'rd': 'retry'}
- BH-S+ (C, T = 600) — s2c-d22-andi: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}

