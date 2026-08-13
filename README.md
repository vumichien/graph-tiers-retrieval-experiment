# Graph tiers retrieval experiment

Does graph-backed retrieval actually beat vector retrieval, and does scoping a
graph to "what is true right now" buy anything on top of that?

This repo is the harness that answers it on a small synthetic world: **30
questions across 4 question types, run through 5 retrieval conditions against
the same model with the same prompt**, where the only thing that changes
between conditions is the context block. Gold answers are derived in code from
the world file, so no answer key was written by hand.

Everything needed to re-run it, and every raw output from the run already in
`experiments/results/`, is here.

---

## The five conditions

| Condition | Context it receives |
|---|---|
| `llm-only` | schema and entity counts, no retrieval |
| `vector` | top-14 documents, one document per entity, dense retrieval |
| `graph-plain` | an LLM plans a traversal; the retrieved subgraph is serialized in full |
| `graph-scoped` | the **same** subgraph, reduced to facts valid at the reference time, lifecycle state resolved |
| `graph-scoped-noprune` | diagnostic: `graph-scoped` with the planner's type filter ignored |

`graph-plain` and `graph-scoped` **share one cached query plan per question**
(`results/plans.json`), so the comparison between them isolates scoping rather
than re-planning. `graph-scoped-noprune` reuses those same plans with
`include_types` ignored, which is how planner-caused failures get separated
from retrieval-caused ones.

## The four question types

Twenty questions, five per type, plus ten more state/policy questions added
later (`Q21`–`Q30`) to widen the smallest cell.

1. **1-hop** — one edge. *"Which courier delivered order O-0002?"*
2. **Multi-hop** — two to three edges. *"Which restaurants has customer C-001 ordered from?"*
3. **Schema-bound aggregate** — needs a definition to be countable at all. *"How many late deliveries does courier K-03 have?"* The late definition is stated inside the question, so this tests counting, not guessing.
4. **State/policy-bound** — a connected, correctly-typed answer is still wrong if it ignores what is current. *"Among the couriers who have delivered for R-01, which ones aren't suspended as of the reference time?"*

The reference time is frozen at **`2026-06-01T12:00:00`**, so "currently" has
exactly one correct answer and the gold key is computed from it.

## The world

Synthetic and seeded: 300 entities and 962 edges across customers, restaurants,
dishes, couriers, orders, complaints, refund-policy versions and courier status
events. Policies carry `valid_from`/`valid_to` windows and get superseded;
couriers get suspended and un-suspended. Without those two, there is no way to
measure the state/policy question type at all.

`world.json` and `questions.json` are committed so you can reproduce the
scoring without regenerating anything.

---

## Reproduce

### 1. Install

```bash
pip install -r requirements.txt
```

### 2. Serve a model

Any OpenAI-compatible endpoint works. The committed run used
`RedHatAI/Qwen3-Coder-Next-NVFP4` served by vLLM as model id `coder`:

```bash
vllm serve RedHatAI/Qwen3-Coder-Next-NVFP4 --served-model-name coder --max-model-len 262144
```

Point the harness at it:

```bash
export LLM_BASE_URL=http://127.0.0.1:8001/v1
export LLM_MODEL=coder
```

### 3. Score the committed run, without running anything

This reproduces every table from the raw per-call outputs already in the repo:

```bash
python experiments/score.py
```

Pool the original 20 questions with the 10 added ones:

```bash
python experiments/score.py --dirs experiments/results experiments/results/wide --out-dir experiments/results/combined
```

### 4. Run it yourself

```bash
python experiments/generate-dataset.py      # writes world.json + docs.jsonl (seeded)
python experiments/generate-questions.py    # writes questions.json with code-derived gold
python experiments/run-conditions.py        # 5 conditions x 30 questions
python experiments/score.py
```

Useful flags on `run-conditions.py`:

| Flag | Effect |
|---|---|
| `--conditions vector graph-scoped` | run a subset |
| `--ids Q21 Q22` | run specific questions |
| `--limit 5` | run only the first N |
| `--out-dir results/wide` | write raw output and a manifest somewhere else |

---

## What is in `results/`

| Path | Contents |
|---|---|
| `raw-*.jsonl` | every prompt, response, query plan and token count, one line per call |
| `plans.json` | the cached query plans shared by `graph-plain` and `graph-scoped` |
| `doc-embeddings.npy` | cached document vectors, so the vector condition is reproducible without re-embedding |
| `run-manifest.json` | the exact configuration a run used |
| `scores.{json,md}` | scored tables, rebuilt from the raw outputs |
| `wide/` | the same for the ten added state/policy questions |
| `combined/` | all 30 questions pooled |

`score.py` reads only the raw outputs, so every published number can be
recomputed without a GPU.

## Caveats that matter if you compare numbers

- **Thirty questions is small.** In a five-question cell, one answer moves the
  number 20 points. Treat per-type figures as directional.
- **Single model, single seed, one run.** vLLM at temperature 0 is not
  bit-reproducible, so even a rerun will not be an exact replication.
- **The retrieval cap binds on aggregates.** Questions ranging over a whole
  entity class get answered from a subgraph truncated at 160 nodes.
- **Templated entity names** (`Restaurant 07`) make embedding retrieval harder
  than real, semantically distinct names would. The vector condition is
  probably understated on 1-hop as a result.
- **Query embeddings for `Q21`–`Q30`** were produced by a newer
  `sentence-transformers` than the original 20; document vectors were reused
  from the committed cache. The graph conditions are unaffected.

## Licence

Code MIT (see `LICENSE`). The generated world and question set are original to
this repo and released **CC-BY-4.0** — no third-party data is included.
