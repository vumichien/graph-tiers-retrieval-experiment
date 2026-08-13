"""Retrieval backends for the three conditions: vector top-k and graph traversal.

The graph side has two serializations of the *same* retrieved subgraph:

  render_facts(sub, scoped=False)   condition 3a - every fact the graph holds,
                                    including policy versions that have expired
                                    and suspensions that were already lifted
  render_facts(sub, scoped=True)    condition 3b - the same subgraph reduced to
                                    what is valid at the reference time, with
                                    lifecycle state resolved into a field

The scoping rule is generic and question-independent: anything carrying a
validity window is dropped unless the window contains AS_OF, and anything
carrying a lifecycle timestamp is replaced by its state at AS_OF. Nothing in
here looks at the question, so 3b cannot smuggle in an answer.
"""

import json
from collections import deque
from datetime import datetime
from pathlib import Path

import networkx as nx
import numpy as np

HERE = Path(__file__).parent

EDGE_LABELS = {
    ("order", "customer"): "placed_by",
    ("order", "restaurant"): "ordered_from",
    ("order", "courier"): "delivered_by",
    ("order", "dish"): "contains",
    ("dish", "restaurant"): "sold_by",
    ("complaint", "order"): "about_order",
    ("complaint", "customer"): "filed_by",
    ("complaint", "restaurant"): "against_restaurant",
    ("complaint", "courier"): "against_courier",
    ("complaint", "policy"): "governed_by",
}


def dt(value):
    return datetime.fromisoformat(value) if value else None


# --------------------------------------------------------------------- graph

def build_graph(world):
    """Typed property graph over the world. Undirected for traversal; edges keep
    their semantic label so the serialized facts read the way the data means."""
    g = nx.Graph()
    g.graph["as_of"] = world["as_of"]

    def add(kind, entity):
        g.add_node(entity["id"], kind=kind, **{k: v for k, v in entity.items() if k != "id"})

    for c in world["customers"]:
        add("customer", c)
    for r in world["restaurants"]:
        add("restaurant", r)
    for d in world["dishes"]:
        add("dish", d)
    for k in world["couriers"]:
        add("courier", k)
    for o in world["orders"]:
        add("order", o)
    for cp in world["complaints"]:
        add("complaint", cp)
    for p in world["policies"]:
        add("policy", p)

    # Courier suspensions live on the courier node: they are facts *about* the
    # courier that carry their own validity window.
    for node, data in g.nodes(data=True):
        if data["kind"] == "courier":
            data["status_events"] = []
    for e in world["courier_status_events"]:
        g.nodes[e["courier_id"]]["status_events"].append(e)

    def link(a, b, label):
        if a in g and b in g:
            g.add_edge(a, b, label=label)

    for d in world["dishes"]:
        link(d["id"], d["restaurant_id"], "sold_by")
    for o in world["orders"]:
        link(o["id"], o["customer_id"], "placed_by")
        link(o["id"], o["restaurant_id"], "ordered_from")
        link(o["id"], o["courier_id"], "delivered_by")
        for did in o["dish_ids"]:
            link(o["id"], did, "contains")
    for cp in world["complaints"]:
        link(cp["id"], cp["order_id"], "about_order")
        link(cp["id"], cp["customer_id"], "filed_by")
        link(cp["id"], cp["restaurant_id"], "against_restaurant")
        link(cp["id"], cp["courier_id"], "against_courier")
        # A complaint is governed by every policy version for its reason - the
        # graph does not know which one is current. That is tier 3's job.
        for p in world["policies"]:
            if p["applies_to_reason"] == cp["reason"]:
                link(cp["id"], p["id"], "governed_by")

    return g


def traverse(g, seed_ids, seed_types, hops, include_types=None, limit=160):
    """Breadth-first subgraph from the seeds, capped. This is the retrieval step
    a graph-backed RAG actually performs once a query has been planned."""
    seeds = [i for i in (seed_ids or []) if i in g]
    # seed_types starts from a whole class, which is only what the question means
    # when it names no specific entity. Planners routinely return both (the id
    # plus its type); honouring both would seed all 150 orders for a question
    # about one order.
    if seed_types and not seeds:
        wanted = {t.rstrip("s") for t in seed_types}
        seeds += [n for n, d in g.nodes(data=True) if d["kind"] in wanted]
    if not seeds:
        return []

    hops = max(0, min(int(hops or 1), 3))
    include = {t.rstrip("s") for t in include_types} if include_types else None

    seen, order, queue = set(seeds), list(dict.fromkeys(seeds)), deque(
        (s, 0) for s in dict.fromkeys(seeds))
    while queue and len(order) < limit:
        node, depth = queue.popleft()
        if depth >= hops:
            continue
        for nbr in g.neighbors(node):
            if nbr in seen:
                continue
            if include and g.nodes[nbr]["kind"] not in include:
                continue
            seen.add(nbr)
            order.append(nbr)
            queue.append((nbr, depth + 1))
            if len(order) >= limit:
                break
    return order[:limit]


HIDE = {"kind", "status_events", "dish_ids"}


def _node_line(g, node, scoped, as_of):
    data = g.nodes[node]
    kind = data["kind"]
    fields = {k: v for k, v in data.items() if k not in HIDE and v is not None}

    if scoped:
        if kind == "complaint":
            resolved = dt(data.get("resolved_at"))
            fields.pop("resolved_at", None)
            fields["currently_open"] = resolved is None or resolved > as_of
        if kind == "order":
            fields["currently_cancelled"] = data.get("status") == "cancelled"
        if kind == "policy":
            fields.pop("valid_from", None)
            fields.pop("valid_to", None)
            fields["status"] = "in effect now"

    line = f"{kind} {node}: " + ", ".join(f"{k}={v}" for k, v in fields.items())

    if kind == "courier":
        events = data.get("status_events") or []
        if scoped:
            active = [e for e in events
                      if dt(e["valid_from"]) <= as_of and (e["valid_to"] is None or dt(e["valid_to"]) > as_of)]
            state = f"suspended ({active[0]['reason']})" if active else "active"
            line += f", current_status={state}"
        else:
            for e in events:
                line += (f" | status_event: {e['status']} from {e['valid_from']}"
                         f" to {e['valid_to'] or 'null'} reason {e['reason']}")
    return line


def render_facts(g, nodes, scoped):
    """Serialize a retrieved subgraph. `scoped` is the whole of condition 3b."""
    as_of = dt(g.graph["as_of"])
    keep = list(nodes)

    if scoped:
        # Drop facts whose validity window does not contain the reference time.
        def valid_now(n):
            d = g.nodes[n]
            if d["kind"] != "policy":
                return True
            return dt(d["valid_from"]) <= as_of and (d["valid_to"] is None or dt(d["valid_to"]) > as_of)
        keep = [n for n in keep if valid_now(n)]

    lines = [_node_line(g, n, scoped, as_of) for n in keep]

    kept = set(keep)
    edges = []
    for a in keep:
        for b in g.neighbors(a):
            if b in kept and a < b:
                edges.append(f"{a} --{g.edges[a, b]['label']}--> {b}")

    header = (f"FACTS VALID AS OF {g.graph['as_of']} (superseded versions and ended states removed)"
              if scoped else "FACTS FROM THE GRAPH")
    return header + "\n\n" + "\n".join(lines) + "\n\nRELATIONSHIPS\n" + "\n".join(sorted(edges))


# -------------------------------------------------------------------- vector

class VectorIndex:
    """Dense top-k over one document per entity. Embeddings are cached on disk so
    reruns do not re-embed the corpus."""

    def __init__(self, docs, embed_fn, cache_path):
        self.docs = docs
        cache = Path(cache_path)
        if cache.exists():
            self.matrix = np.load(cache)
            if self.matrix.shape[0] != len(docs):
                self.matrix = self._embed(embed_fn, cache)
        else:
            self.matrix = self._embed(embed_fn, cache)

    def _embed(self, embed_fn, cache):
        vectors = np.array(embed_fn([d["text"] for d in self.docs]), dtype=np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True) + 1e-9
        np.save(cache, vectors)
        return vectors

    def search(self, query_vec, k):
        q = np.array(query_vec, dtype=np.float32)
        q /= np.linalg.norm(q) + 1e-9
        scores = self.matrix @ q
        top = np.argsort(-scores)[:k]
        return [self.docs[i] for i in top]


def load_docs(path=None):
    path = Path(path or HERE / "docs.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
