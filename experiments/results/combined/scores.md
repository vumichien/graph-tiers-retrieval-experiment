# Scores

## Accuracy by question type

| Condition | 1-hop | multi-hop | aggregate | state/policy | overall | mean ctx tokens |
|---|---|---|---|---|---|---|
| `llm-only` | 0% (0/5) | 0% (0/5) | 20% (1/5) | 7% (1/15) | **7%** | 421 |
| `vector` | 80% (4/5) | 40% (2/5) | 0% (0/5) | 47% (7/15) | **43%** | 1399 |
| `graph-plain` | 100% (5/5) | 40% (2/5) | 20% (1/5) | 60% (9/15) | **57%** | 4783 |
| `graph-scoped` | 100% (5/5) | 40% (2/5) | 20% (1/5) | 67% (10/15) | **60%** | 4706 |
| `graph-scoped-noprune` | 100% (5/5) | 60% (3/5) | 20% (1/5) | 67% (10/15) | **63%** | 11760 |

## Per-question correctness

| Q | type | `llm-only` | `vector` | `graph-plain` | `graph-scoped` | `graph-scoped-noprune` | gold |
|---|---|---|---|---|---|---|---|
| Q01 | 1-hop | MISS | ok | ok | ok | ok | `K-03` |
| Q02 | 1-hop | MISS | ok | ok | ok | ok | `R-02` |
| Q03 | 1-hop | MISS | ok | ok | ok | ok | `refunded` |
| Q04 | 1-hop | MISS | MISS | ok | ok | ok | `C-002` |
| Q05 | 1-hop | MISS | ok | ok | ok | ok | `35` |
| Q06 | multi-hop | MISS | ok | ok | ok | ok | `K-08` |
| Q07 | multi-hop | MISS | MISS | MISS | MISS | MISS | `R-06` |
| Q08 | multi-hop | MISS | MISS | ok | ok | ok | `C-008, C-024` |
| Q09 | multi-hop | MISS | MISS | MISS | MISS | ok | `R-02, R-05` |
| Q10 | multi-hop | MISS | ok | MISS | MISS | MISS | `K-03` |
| Q11 | aggregate | MISS | MISS | MISS | MISS | MISS | `7` |
| Q12 | aggregate | ok | MISS | MISS | MISS | MISS | `K-01` |
| Q13 | aggregate | MISS | MISS | MISS | MISS | MISS | `7` |
| Q14 | aggregate | MISS | MISS | ok | ok | ok | `4060` |
| Q15 | aggregate | MISS | MISS | MISS | MISS | MISS | `6` |
| Q16 | state/policy | MISS | ok | ok | ok | ok | `POL-MISSING-V2` |
| Q17 | state/policy | MISS | MISS | MISS | MISS | MISS | `3` |
| Q18 | state/policy | MISS | ok | ok | ok | ok | `K-01, K-02, K-09` |
| Q19 | state/policy | MISS | MISS | MISS | ok | MISS | `K-03, K-04, K-05, K-10, K-11, K-12, K-13, K-14, K-15` |
| Q20 | state/policy | MISS | ok | ok | ok | ok | `POL-LATE-V2` |
| Q21 | state/policy | MISS | ok | ok | MISS | ok | `POL-LATE-V1` |
| Q22 | state/policy | MISS | MISS | ok | MISS | MISS | `POL-MISSING-V1` |
| Q23 | state/policy | ok | ok | ok | ok | ok | `no` |
| Q24 | state/policy | MISS | MISS | MISS | ok | MISS | `12` |
| Q25 | state/policy | MISS | MISS | MISS | ok | ok | `K-01, K-02` |
| Q26 | state/policy | MISS | MISS | MISS | MISS | MISS | `4` |
| Q27 | state/policy | MISS | MISS | ok | ok | ok | `R-09` |
| Q28 | state/policy | MISS | ok | ok | ok | ok | `damaged_packaging` |
| Q29 | state/policy | MISS | MISS | MISS | MISS | ok | `K-05, K-10, K-12, K-15` |
| Q30 | state/policy | MISS | ok | ok | ok | ok | `K-09` |

## Failure examples (wrong answers with the gold beside them)

### `llm-only` - 28 wrong
- **Q01** (1-hop) said `K-01` | gold `K-03`
- **Q02** (1-hop) said `R-01` | gold `R-02`
- **Q03** (1-hop) said `pending` | gold `refunded`
- **Q04** (1-hop) said `C-004` | gold `C-002`
- **Q05** (1-hop) said `15` | gold `35`
- **Q06** (multi-hop) said `K-01` | gold `K-08`

### `vector` - 17 wrong
- **Q04** (1-hop) said `C-004` | gold `C-002`
- **Q07** (multi-hop) said `R-05` | gold `R-06`
- **Q08** (multi-hop) said `C-024` | gold `C-008, C-024`
- **Q09** (multi-hop) said `None of the orders listed were placed by customer C-001` | gold `R-02, R-05`
- **Q11** (aggregate) said `0` | gold `7`
- **Q12** (aggregate) said `K-02` | gold `K-01`

### `graph-plain` - 13 wrong
- **Q07** (multi-hop) said `R-05` | gold `R-06`
- **Q09** (multi-hop) said `None` | gold `R-02, R-05`
- **Q10** (multi-hop) said `Courier-001, Courier-002` | gold `K-03`
- **Q11** (aggregate) said `4` | gold `7`
- **Q12** (aggregate) said `K-03` | gold `K-01`
- **Q13** (aggregate) said `4` | gold `7`

### `graph-scoped` - 12 wrong
- **Q07** (multi-hop) said `R-05` | gold `R-06`
- **Q09** (multi-hop) said `No restaurants listed in the provided data` | gold `R-02, R-05`
- **Q10** (multi-hop) said `Courier-001, Courier-003` | gold `K-03`
- **Q11** (aggregate) said `4` | gold `7`
- **Q12** (aggregate) said `K-03` | gold `K-01`
- **Q13** (aggregate) said `4` | gold `7`

### `graph-scoped-noprune` - 11 wrong
- **Q07** (multi-hop) said `R-05` | gold `R-06`
- **Q10** (multi-hop) said `K-03, K-12` | gold `K-03`
- **Q11** (aggregate) said `5` | gold `7`
- **Q12** (aggregate) said `K-03` | gold `K-01`
- **Q13** (aggregate) said `3` | gold `7`
- **Q15** (aggregate) said `10` | gold `6`
