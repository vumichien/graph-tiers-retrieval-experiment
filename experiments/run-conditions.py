"""Run every question through every condition and save raw outputs.

Conditions (identical model, identical prompt template - only the context block
differs):

  llm-only       schema + counts, no retrieval               the floor
  vector         dense top-k over one document per entity     ordinary RAG
  graph-plain    LLM plans a traversal, subgraph is returned  condition 3a
  graph-scoped   same traversal, reduced to what is valid now condition 3b

Usage:
  python run-conditions.py                 all conditions, all questions
  python run-conditions.py --conditions vector --limit 3      smoke test

Endpoints are environment-configurable so the same script runs against any
OpenAI-compatible server:
  LLM_BASE_URL (default http://127.0.0.1:8001/v1), LLM_MODEL, EMBED_MODEL
"""

import argparse
import importlib.util
import json
import os
import re
import time
from pathlib import Path

import requests

HERE = Path(__file__).parent
RESULTS = HERE / "results"
RESULTS.mkdir(exist_ok=True)

LLM_BASE_URL = os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8001/v1")
LLM_MODEL = os.environ.get("LLM_MODEL", "coder")
EMBED_MODEL = os.environ.get("EMBED_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
TEMPERATURE = 0.0
SEED = 20260812
MAX_ANSWER_TOKENS = 120
VECTOR_K = int(os.environ.get("VECTOR_K", "14"))
GRAPH_LIMIT = int(os.environ.get("GRAPH_LIMIT", "160"))


def load_module(stem):
    """Import a sibling module whose filename uses kebab-case."""
    spec = importlib.util.spec_from_file_location(stem.replace("-", "_"), HERE / f"{stem}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


R = load_module("retrieval-lib")


# ----------------------------------------------------------------- model calls

def chat(messages, max_tokens=MAX_ANSWER_TOKENS):
    """One completion. Returns (text, prompt_tokens, completion_tokens)."""
    payload = {
        "model": LLM_MODEL, "messages": messages, "temperature": TEMPERATURE,
        "max_tokens": max_tokens, "seed": SEED,
    }
    last = None
    for attempt in range(4):
        try:
            resp = requests.post(f"{LLM_BASE_URL}/chat/completions", json=payload, timeout=180)
            resp.raise_for_status()
            data = resp.json()
            usage = data.get("usage") or {}
            return (data["choices"][0]["message"]["content"] or "",
                    usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
        except Exception as exc:                      # transient server/network
            last = exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"chat failed after retries: {last}")


_embedder = None


def embed_texts(texts):
    global _embedder
    if _embedder is None:
        from sentence_transformers import SentenceTransformer
        _embedder = SentenceTransformer(EMBED_MODEL)
    return _embedder.encode(texts, batch_size=64, show_progress_bar=False).tolist()


# --------------------------------------------------------------------- prompts

ANSWER_PROMPT = """You answer questions about a food delivery company's data.

{context}

QUESTION: {question}

Answer using only the information above. Reply with ONLY the answer itself on a \
single line: an id, a number, a single word, or a comma-separated list of ids. \
No explanation, no units, no sentences."""

PLAN_PROMPT = """You plan a retrieval query over a property graph.

Node types: customer, restaurant, dish, courier, order, complaint, policy
Id formats: C-001 customer, R-01 restaurant, D-001 dish, K-01 courier, \
O-0001 order, CP-001 complaint, POL-<REASON>-V<n> policy
Relationships: order placed_by customer | order ordered_from restaurant | \
order delivered_by courier | order contains dish | dish sold_by restaurant | \
complaint about_order order | complaint filed_by customer | \
complaint against_restaurant restaurant | complaint against_courier courier | \
complaint governed_by policy

QUESTION: {question}

Return ONLY a JSON object with these keys:
{{"seed_ids": [ids named in the question], "seed_types": [node types to start \
from when the question ranges over a whole class, else empty], "hops": 1 to 3, \
"include_types": [restrict expansion to these types, or empty for all]}}"""

ID_PATTERN = re.compile(r"\b(?:C-\d{3}|R-\d{2}|D-\d{3}|K-\d{2}|O-\d{4}|CP-\d{3}|POL-[A-Z]+-V\d)\b")


def parse_plan(text, question):
    """Read the planner's JSON; fall back to ids mentioned in the question."""
    match = re.search(r"\{.*\}", text or "", re.S)
    if match:
        try:
            plan = json.loads(match.group())
            if isinstance(plan, dict):
                return {
                    "seed_ids": plan.get("seed_ids") or [],
                    "seed_types": plan.get("seed_types") or [],
                    "hops": plan.get("hops") or 2,
                    "include_types": plan.get("include_types") or [],
                }, False
        except json.JSONDecodeError:
            pass
    return {"seed_ids": ID_PATTERN.findall(question), "seed_types": [], "hops": 2,
            "include_types": []}, True


def extract_answer(text):
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return ""
    answer = lines[-1]
    answer = re.sub(r"^(answer|final answer)\s*[:\-]\s*", "", answer, flags=re.I)
    return answer.strip().strip("`*\"'").rstrip(".").strip()


# ------------------------------------------------------------------ conditions

def context_llm_only(_qid, _question, state):
    return state["summary"], {}


def context_vector(_qid, question, state):
    hits = state["index"].search(embed_texts([question])[0], VECTOR_K)
    body = "RETRIEVED DOCUMENTS\n\n" + "\n".join(f"- {h['text']}" for h in hits)
    return body, {"retrieved_ids": [h["id"] for h in hits]}


def get_plan(qid, question, state):
    """Plan once per question and reuse it for both graph conditions.

    3a and 3b must differ only in scoping. Planning separately would let planner
    variance leak into the comparison - which it did: the same question produced
    two different plans on two runs, and one of them retrieved 80x more nodes.
    """
    cache = state["plans"]
    if qid not in cache:
        text, ptok, ctok = chat(
            [{"role": "user", "content": PLAN_PROMPT.format(question=question)}], max_tokens=200)
        plan, fell_back = parse_plan(text, question)
        cache[qid] = {"plan": plan, "plan_fallback": fell_back, "plan_raw": text,
                      "plan_prompt_tokens": ptok, "plan_completion_tokens": ctok}
        (RESULTS / "plans.json").write_text(json.dumps(cache, indent=2), encoding="utf-8")
    return cache[qid]


def _graph_context(qid, question, state, scoped, ignore_include=False):
    cached = get_plan(qid, question, state)
    plan = cached["plan"]
    include = [] if ignore_include else plan["include_types"]
    nodes = R.traverse(state["graph"], plan["seed_ids"], plan["seed_types"], plan["hops"],
                       include, limit=GRAPH_LIMIT)
    if not nodes:                                   # planner produced nothing usable
        nodes = R.traverse(state["graph"], ID_PATTERN.findall(question), [], 2, [], limit=GRAPH_LIMIT)
    body = R.render_facts(state["graph"], nodes, scoped=scoped)
    return body, {**cached, "retrieved_ids": nodes}


def context_graph_plain(qid, question, state):
    return _graph_context(qid, question, state, scoped=False)


def context_graph_scoped(qid, question, state):
    return _graph_context(qid, question, state, scoped=True)


def context_graph_scoped_noprune(qid, question, state):
    """Diagnostic condition: identical to graph-scoped except the planner's
    include_types filter is ignored. It separates 'the graph could not answer'
    from 'the planner pruned the hop it needed to travel through'."""
    return _graph_context(qid, question, state, scoped=True, ignore_include=True)


CONDITIONS = {
    "llm-only": context_llm_only,
    "vector": context_vector,
    "graph-plain": context_graph_plain,
    "graph-scoped": context_graph_scoped,
    "graph-scoped-noprune": context_graph_scoped_noprune,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--conditions", nargs="*", default=list(CONDITIONS))
    ap.add_argument("--limit", type=int, default=0, help="run only the first N questions")
    ap.add_argument("--ids", nargs="*", default=None, help="run only these question ids")
    ap.add_argument("--out-dir", default=None,
                    help="write raw-*.jsonl and the manifest here instead of results/, so a "
                         "later run does not overwrite an earlier one")
    args = ap.parse_args()

    out_dir = Path(args.out_dir) if args.out_dir else RESULTS
    out_dir.mkdir(parents=True, exist_ok=True)

    world = json.loads((HERE / "world.json").read_text(encoding="utf-8"))
    questions = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))
    if args.ids:
        wanted = set(args.ids)
        questions = [q for q in questions if q["id"] in wanted]
        missing = wanted - {q["id"] for q in questions}
        assert not missing, f"unknown question ids: {sorted(missing)}"
    if args.limit:
        questions = questions[:args.limit]

    state = {
        "summary": (HERE / "world-summary.txt").read_text(encoding="utf-8"),
        "graph": R.build_graph(world),
        "index": None,
        "plans": json.loads((RESULTS / "plans.json").read_text(encoding="utf-8"))
        if (RESULTS / "plans.json").exists() else {},
    }
    if "vector" in args.conditions:
        state["index"] = R.VectorIndex(R.load_docs(), embed_texts, RESULTS / "doc-embeddings.npy")

    for condition in args.conditions:
        builder = CONDITIONS[condition]
        out_path = out_dir / f"raw-{condition}.jsonl"
        started = time.time()
        with out_path.open("w", encoding="utf-8") as fh:
            for q in questions:
                context, meta = builder(q["id"], q["question"], state)
                prompt = ANSWER_PROMPT.format(context=context, question=q["question"])
                text, ptok, ctok = chat([{"role": "user", "content": prompt}])
                record = {
                    "question_id": q["id"], "type": q["type"], "condition": condition,
                    "question": q["question"], "gold": q["gold"], "answer_kind": q["answer_kind"],
                    "raw_response": text, "answer": extract_answer(text),
                    "answer_prompt_tokens": ptok, "answer_completion_tokens": ctok,
                    "context_chars": len(context), **meta,
                }
                fh.write(json.dumps(record) + "\n")
                print(f"{condition:13} {q['id']} [{q['type']:9}] "
                      f"ptok={ptok:6} answer={record['answer'][:48]!r}", flush=True)
        print(f"-> {out_path.name} ({time.time() - started:.0f}s)\n", flush=True)

    manifest = {
        "llm_model": LLM_MODEL, "llm_base_url": LLM_BASE_URL, "embed_model": EMBED_MODEL,
        "temperature": TEMPERATURE, "seed": SEED, "vector_k": VECTOR_K,
        "graph_node_limit": GRAPH_LIMIT, "max_answer_tokens": MAX_ANSWER_TOKENS,
        "as_of": world["as_of"], "dataset_seed": world["seed"], "n_questions": len(questions),
        "conditions": args.conditions,
        "question_ids": [q["id"] for q in questions],
    }
    (out_dir / "run-manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"wrote {out_dir/'run-manifest.json'}")


if __name__ == "__main__":
    main()
