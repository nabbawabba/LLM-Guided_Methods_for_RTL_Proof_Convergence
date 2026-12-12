### Draw 23 (all-8)

| Case | Prop. | BH alone | BH-S T = 450 | BH-S T = 600 | BH-S+ (C, T = 600) |
|---|---|---|---|---|---|
| ADD | RD | 447 | 447 | 447 | 447 |
| ADD | PC | 1,238 | 534 | 695 | 699 |
| XORI | RD | 508 | 550 | 508 | 508 |
| XORI | PC | 1,556 | 540 | 692 | 704 |
| SRAI | RD | 594 | 599 | 594 | 594 |
| SRAI | PC | 1,776 | 529 | 680 | 703 |
| JALR | RD | — | **555** | **712** | **710** |
| JALR | PC | 284 | 284 | 284 | 284 |
| SW | RD | 69 | 69 | 69 | 69 |
| SW | PC | 484 | 570 | 484 | 484 |
| BGE | RD | — | — | — | — |
| BGE | PC | — | — | — | — |
| ANDI | RD | 296 | 296 | 296 | 296 |
| ANDI | PC | 605 | 534 | 696 | 702 |
| SB | RD | 69 | 69 | 69 | 69 |
| SB | PC | 252 | 252 | 252 | 252 |
| SLT | RD | 67 | 67 | 67 | 67 |
| SLT | PC | 1,783 | 540 | 682 | 705 |
| **Proved (of 18)** | | 15 | 16 | 16 | 16 |
| **Total time of the nine instructions (s)** | | 11,293 | 5,934 | 6,693 | 6,758 |

- BH-S T = 450 — BH-S T = 450 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S T = 600 — BH-S T = 600 open: BGE RD (pool: undetermined); BGE PC (pool: undetermined)
- BH-S+ (C, T = 600) — s2c-d23-add: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d23-xori: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d23-srai: end lanes_ended; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d23-jalr: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d23-bge: end lanes_ended; credits {}
- BH-S+ (C, T = 600) — s2c-d23-andi: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}
- BH-S+ (C, T = 600) — s2c-d23-slt: end closed_by_F_before_L; credits {'pc': 'F', 'rd': 'F'}

