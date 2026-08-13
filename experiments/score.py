"""Score raw condition outputs against the gold key and emit tables.

Scoring is exact match after normalization, chosen per answer kind:
  id        case-insensitive string match
  number    first integer in the reply, so "7" and "7 orders" both count
  text      case-insensitive word match
  id_list   set comparison, so order does not matter but a missing or extra id fails

Anything the model wraps in a sentence still scores if the answer itself is
right; nothing is scored right by partial credit.

Usage:
  python score.py                                    results/ -> results/scores.{json,md}
  python score.py --dirs results results/wide --out-dir results/wide
                                                     score several runs as one set
"""

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).parent
RESULTS = HERE / "results"
TYPES = ["hop1", "multihop", "aggregate", "state"]
TYPE_LABEL = {"hop1": "1-hop", "multihop": "multi-hop", "aggregate": "aggregate", "state": "state/policy"}
ORDER = ["llm-only", "vector", "graph-plain", "graph-scoped", "graph-scoped-noprune"]


def norm_id(value):
    return str(value).strip().upper().strip(".,")


def norm_list(value):
    if isinstance(value, list):
        parts = value
    else:
        parts = re.split(r"[,\s;]+", str(value))
    return {norm_id(p) for p in parts if str(p).strip()}


def first_int(value):
    match = re.search(r"-?\d[\d,]*", str(value).replace(" ", ""))
    return int(match.group().replace(",", "")) if match else None


def is_correct(answer, gold, kind):
    if answer is None or answer == "":
        return False
    if kind == "number":
        return first_int(answer) == first_int(gold)
    if kind == "id":
        return norm_id(answer) == norm_id(gold)
    if kind == "text":
        return str(answer).strip().lower().rstrip(".") == str(gold).strip().lower()
    if kind == "id_list":
        return norm_list(answer) == norm_list(gold)
    raise ValueError(kind)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dirs", nargs="*", default=[str(RESULTS)],
                    help="directories holding raw-*.jsonl; several are pooled into one set")
    ap.add_argument("--out-dir", default=None, help="where scores.{json,md} go (default: first --dirs)")
    args = ap.parse_args()

    dirs = [Path(d) for d in args.dirs]
    out_dir = Path(args.out_dir) if args.out_dir else dirs[0]
    out_dir.mkdir(parents=True, exist_ok=True)

    rows = []
    for d in dirs:
        for path in sorted(d.glob("raw-*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rows.append(json.loads(line))
    if not rows:
        raise SystemExit(f"no raw-*.jsonl in {dirs} - run run-conditions.py first")

    for r in rows:
        r["correct"] = is_correct(r["answer"], r["gold"], r["answer_kind"])
        r["total_prompt_tokens"] = r.get("answer_prompt_tokens", 0) + r.get("plan_prompt_tokens", 0)

    conditions = [c for c in ORDER if any(r["condition"] == c for r in rows)]
    by = defaultdict(list)
    for r in rows:
        by[(r["condition"], r["type"])].append(r)
        by[(r["condition"], "ALL")].append(r)

    def acc(condition, qtype):
        items = by[(condition, qtype)]
        return (sum(1 for i in items if i["correct"]) / len(items), len(items)) if items else (0.0, 0)

    scores = {"by_condition": {}, "per_question": {}}
    for c in conditions:
        entry = {"accuracy": {}, "counts": {}}
        for t in TYPES + ["ALL"]:
            a, n = acc(c, t)
            entry["accuracy"][t] = round(a, 4)
            entry["counts"][t] = n
        items = by[(c, "ALL")]
        entry["mean_answer_prompt_tokens"] = round(
            sum(i["answer_prompt_tokens"] for i in items) / len(items), 1)
        entry["mean_total_prompt_tokens"] = round(
            sum(i["total_prompt_tokens"] for i in items) / len(items), 1)
        entry["planner_fallbacks"] = sum(1 for i in items if i.get("plan_fallback"))
        scores["by_condition"][c] = entry

    for r in rows:
        scores["per_question"].setdefault(r["question_id"], {})[r["condition"]] = {
            "correct": r["correct"], "answer": r["answer"], "gold": r["gold"],
            "answer_prompt_tokens": r["answer_prompt_tokens"],
        }

    (out_dir / "scores.json").write_text(json.dumps(scores, indent=2), encoding="utf-8")

    # ------------------------------------------------------------- markdown
    out = ["# Scores", "", "## Accuracy by question type", "",
           "| Condition | " + " | ".join(TYPE_LABEL[t] for t in TYPES) + " | overall | mean ctx tokens |",
           "|---|" + "---|" * (len(TYPES) + 2)]
    for c in conditions:
        e = scores["by_condition"][c]
        cells = [f"{e['accuracy'][t]*100:.0f}% ({int(e['accuracy'][t]*e['counts'][t])}/{e['counts'][t]})"
                 for t in TYPES]
        out.append(f"| `{c}` | " + " | ".join(cells) +
                   f" | **{e['accuracy']['ALL']*100:.0f}%** | {e['mean_answer_prompt_tokens']:.0f} |")

    out += ["", "## Per-question correctness", "",
            "| Q | type | " + " | ".join(f"`{c}`" for c in conditions) + " | gold |",
            "|---|---|" + "---|" * (len(conditions) + 1)]
    qids = sorted(scores["per_question"])
    qtype = {r["question_id"]: r["type"] for r in rows}
    for q in qids:
        marks = []
        for c in conditions:
            cell = scores["per_question"][q].get(c)
            marks.append("ok" if cell and cell["correct"] else "MISS" if cell else "-")
        gold = next(r["gold"] for r in rows if r["question_id"] == q)
        gold = ", ".join(gold) if isinstance(gold, list) else gold
        out.append(f"| {q} | {TYPE_LABEL[qtype[q]]} | " + " | ".join(marks) + f" | `{gold}` |")

    # Failure examples, richest first: wrong where another condition was right.
    out += ["", "## Failure examples (wrong answers with the gold beside them)", ""]
    for c in conditions:
        misses = [r for r in rows if r["condition"] == c and not r["correct"]]
        out.append(f"### `{c}` - {len(misses)} wrong")
        for r in misses[:6]:
            gold = ", ".join(r["gold"]) if isinstance(r["gold"], list) else r["gold"]
            out.append(f"- **{r['question_id']}** ({TYPE_LABEL[r['type']]}) said `{r['answer'][:90]}` "
                       f"| gold `{gold}`")
        out.append("")

    (out_dir / "scores.md").write_text("\n".join(out), encoding="utf-8")

    print("\n".join(out[:6 + len(conditions)]))
    print(f"\nwrote {out_dir/'scores.json'} and {out_dir/'scores.md'}")


if __name__ == "__main__":
    main()
