# Scores

## Accuracy by question type

| Condition | 1-hop | multi-hop | aggregate | state/policy | overall | mean ctx tokens |
|---|---|---|---|---|---|---|
| `llm-only` | 0% (0/0) | 0% (0/0) | 0% (0/0) | 10% (1/10) | **10%** | 427 |
| `vector` | 0% (0/0) | 0% (0/0) | 0% (0/0) | 40% (4/10) | **40%** | 1193 |
| `graph-plain` | 0% (0/0) | 0% (0/0) | 0% (0/0) | 60% (6/10) | **60%** | 5535 |
| `graph-scoped` | 0% (0/0) | 0% (0/0) | 0% (0/0) | 60% (6/10) | **60%** | 5353 |
| `graph-scoped-noprune` | 0% (0/0) | 0% (0/0) | 0% (0/0) | 70% (7/10) | **70%** | 15525 |

## Per-question correctness

| Q | type | `llm-only` | `vector` | `graph-plain` | `graph-scoped` | `graph-scoped-noprune` | gold |
|---|---|---|---|---|---|---|---|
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

### `llm-only` - 9 wrong
- **Q21** (state/policy) said `POL-late_delivery-V2` | gold `POL-LATE-V1`
- **Q22** (state/policy) said `POL-REASON-V1` | gold `POL-MISSING-V1`
- **Q24** (state/policy) said `11` | gold `12`
- **Q25** (state/policy) said `K-04,K-07` | gold `K-01, K-02`
- **Q26** (state/policy) said `0` | gold `4`
- **Q27** (state/policy) said `R-07` | gold `R-09`

### `vector` - 6 wrong
- **Q22** (state/policy) said `None of the provided complaints include CP-002` | gold `POL-MISSING-V1`
- **Q24** (state/policy) said `K-03, K-05, K-06, K-07, K-08, K-10, K-12, K-13, K-14` | gold `12`
- **Q25** (state/policy) said `K-04` | gold `K-01, K-02`
- **Q26** (state/policy) said `0` | gold `4`
- **Q27** (state/policy) said `R-12` | gold `R-09`
- **Q29** (state/policy) said `K-05` | gold `K-05, K-10, K-12, K-15`

### `graph-plain` - 4 wrong
- **Q24** (state/policy) said `10` | gold `12`
- **Q25** (state/policy) said `K-03, K-04, K-13, K-14, K-15` | gold `K-01, K-02`
- **Q26** (state/policy) said `0` | gold `4`
- **Q29** (state/policy) said `None of the provided information specifies courier IDs or their availability status as of ` | gold `K-05, K-10, K-12, K-15`

### `graph-scoped` - 4 wrong
- **Q21** (state/policy) said `POL-LATE-V2` | gold `POL-LATE-V1`
- **Q22** (state/policy) said `POL-MISSING-V2` | gold `POL-MISSING-V1`
- **Q26** (state/policy) said `3` | gold `4`
- **Q29** (state/policy) said `None of the provided facts specify any couriers or their availability status` | gold `K-05, K-10, K-12, K-15`

### `graph-scoped-noprune` - 3 wrong
- **Q22** (state/policy) said `POL-MISSING-V2` | gold `POL-MISSING-V1`
- **Q24** (state/policy) said `9` | gold `12`
- **Q26** (state/policy) said `2` | gold `4`
