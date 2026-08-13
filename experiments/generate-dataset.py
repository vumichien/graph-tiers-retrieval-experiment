"""Generate the synthetic food-delivery world used by all experiment conditions.

Writes three artifacts next to this script:
  world.json   structured entities + edges + validity windows (source of truth)
  docs.jsonl   one natural-language document per entity (input to vector RAG)
  world-summary.txt  schema + counts only (input to the LLM-only baseline)

Everything is derived from a fixed seed, so the whole experiment reproduces
exactly. The world deliberately carries *state over time* - superseded policy
versions, courier suspensions, complaints that get resolved - because the
state/policy-bound question type exists to test whether a retrieval condition
can tell "true once" from "true right now".
"""

import json
import random
from datetime import datetime, timedelta
from pathlib import Path

SEED = 20260812
OUT = Path(__file__).parent

# The frozen "now" for the whole experiment. Every question that asks what is
# currently true is evaluated against this instant, so gold answers are stable.
AS_OF = datetime(2026, 6, 1, 12, 0, 0)
WORLD_START = datetime(2026, 3, 1)

N_CUSTOMERS = 30
N_RESTAURANTS = 12
N_COURIERS = 15
N_ORDERS = 150
N_COMPLAINTS = 40

CUISINES = ["ramen", "pizza", "sushi", "curry", "burgers", "dumplings"]
DISTRICTS = ["Kita", "Chuo", "Minami", "Higashi", "Nishi"]
COMPLAINT_REASONS = ["late_delivery", "missing_item", "damaged_packaging"]

# Refund policies. Two of the three families have been superseded mid-world:
# the old version is still a real fact in the graph, it is just no longer the
# one in effect. That gap is the whole point of the context-scoped condition.
POLICIES = [
    # id, family/reason, version, valid_from, valid_to, rule text
    ("POL-LATE-V1", "late_delivery", 1, datetime(2026, 1, 1), datetime(2026, 5, 1),
     "Refund 50% of the order total when delivery is more than 20 minutes late."),
    ("POL-LATE-V2", "late_delivery", 2, datetime(2026, 5, 1), None,
     "Refund 100% of the delivery fee plus 20% of the order total when delivery is more than 15 minutes late."),
    ("POL-MISSING-V1", "missing_item", 1, datetime(2026, 1, 1), datetime(2026, 4, 15),
     "Refund the price of the missing item only."),
    ("POL-MISSING-V2", "missing_item", 2, datetime(2026, 4, 15), None,
     "Refund the price of the missing item plus a 500 JPY credit."),
    ("POL-DAMAGE-V1", "damaged_packaging", 1, datetime(2026, 1, 1), None,
     "Refund 30% of the order total; no credit."),
]


def iso(dt):
    return dt.isoformat() if dt else None


def build_world(rng):
    world = {
        "as_of": iso(AS_OF),
        "seed": SEED,
        "customers": [],
        "restaurants": [],
        "dishes": [],
        "couriers": [],
        "orders": [],
        "complaints": [],
        "policies": [],
        "courier_status_events": [],
    }

    for i in range(1, N_CUSTOMERS + 1):
        world["customers"].append({
            "id": f"C-{i:03d}",
            "name": f"Customer {i:03d}",
            "district": rng.choice(DISTRICTS),
            "joined_at": iso(WORLD_START - timedelta(days=rng.randint(30, 400))),
        })

    for i in range(1, N_RESTAURANTS + 1):
        world["restaurants"].append({
            "id": f"R-{i:02d}",
            "name": f"Restaurant {i:02d}",
            "cuisine": rng.choice(CUISINES),
            "district": rng.choice(DISTRICTS),
        })

    dish_id = 1
    for r in world["restaurants"]:
        for _ in range(rng.randint(3, 5)):
            world["dishes"].append({
                "id": f"D-{dish_id:03d}",
                "name": f"Dish {dish_id:03d}",
                "restaurant_id": r["id"],
                "price_jpy": rng.choice([680, 880, 1080, 1280, 1580]),
            })
            dish_id += 1

    # Couriers. A few are suspended as of AS_OF; one suspension has already been
    # lifted, so "was suspended at some point" and "is suspended now" differ.
    suspended_now = set(rng.sample([f"K-{i:02d}" for i in range(1, N_COURIERS + 1)], 3))
    lifted = rng.choice([k for k in [f"K-{i:02d}" for i in range(1, N_COURIERS + 1)]
                         if k not in suspended_now])
    for i in range(1, N_COURIERS + 1):
        cid = f"K-{i:02d}"
        world["couriers"].append({
            "id": cid,
            "name": f"Courier {i:02d}",
            "vehicle": rng.choice(["bike", "scooter", "car"]),
            "hired_at": iso(WORLD_START - timedelta(days=rng.randint(10, 300))),
        })
        if cid in suspended_now:
            start = AS_OF - timedelta(days=rng.randint(3, 25))
            world["courier_status_events"].append({
                "courier_id": cid, "status": "suspended",
                "valid_from": iso(start), "valid_to": None,
                "reason": rng.choice(["repeated late deliveries", "customer complaint", "document expired"]),
            })
        elif cid == lifted:
            start = AS_OF - timedelta(days=60)
            world["courier_status_events"].append({
                "courier_id": cid, "status": "suspended",
                "valid_from": iso(start), "valid_to": iso(start + timedelta(days=20)),
                "reason": "document expired",
            })

    for pid, reason, version, vfrom, vto, rule in POLICIES:
        world["policies"].append({
            "id": pid, "applies_to_reason": reason, "version": version,
            "valid_from": iso(vfrom), "valid_to": iso(vto), "rule": rule,
        })

    # Orders. promised_at vs delivered_at defines lateness; some are refunded or
    # cancelled, which matters for "currently" questions.
    for i in range(1, N_ORDERS + 1):
        cust = rng.choice(world["customers"])
        rest = rng.choice(world["restaurants"])
        cour = rng.choice(world["couriers"])
        placed = WORLD_START + timedelta(
            days=rng.randint(0, 89), hours=rng.randint(9, 21), minutes=rng.randint(0, 59))
        promised = placed + timedelta(minutes=rng.randint(30, 45))
        late_minutes = rng.choice([0, 0, 0, 5, 10, 18, 25, 35, 50])
        delivered = promised + timedelta(minutes=late_minutes)
        status = rng.choices(["delivered", "refunded", "cancelled"], weights=[85, 10, 5])[0]
        dishes = [d["id"] for d in world["dishes"] if d["restaurant_id"] == rest["id"]]
        world["orders"].append({
            "id": f"O-{i:04d}",
            "customer_id": cust["id"],
            "restaurant_id": rest["id"],
            "courier_id": cour["id"],
            "dish_ids": rng.sample(dishes, min(len(dishes), rng.randint(1, 2))),
            "placed_at": iso(placed),
            "promised_at": iso(promised),
            "delivered_at": iso(delivered) if status != "cancelled" else None,
            "late_minutes": late_minutes if status != "cancelled" else 0,
            "is_late": bool(late_minutes > 15 and status != "cancelled"),
            "status": status,
            "total_jpy": rng.choice([980, 1380, 1780, 2280, 2880]),
        })

    # Complaints. Roughly half are still open as of AS_OF.
    for i in range(1, N_COMPLAINTS + 1):
        order = rng.choice([o for o in world["orders"] if o["status"] != "cancelled"])
        opened = datetime.fromisoformat(order["placed_at"]) + timedelta(hours=rng.randint(1, 72))
        resolved = None
        if rng.random() < 0.5:
            resolved = opened + timedelta(days=rng.randint(1, 40))
            if resolved > AS_OF:      # resolution has not happened yet at AS_OF
                resolved = None
        world["complaints"].append({
            "id": f"CP-{i:03d}",
            "order_id": order["id"],
            "customer_id": order["customer_id"],
            "restaurant_id": order["restaurant_id"],
            "courier_id": order["courier_id"],
            "reason": rng.choice(COMPLAINT_REASONS),
            "opened_at": iso(opened),
            "resolved_at": iso(resolved),
            "severity": rng.choice(["low", "medium", "high"]),
        })

    return world


def entity_docs(world):
    """One natural-language document per entity - the vector-RAG corpus.

    Each document states the entity's own facts and names its direct neighbours,
    which is what a sensible RAG pipeline over this data would index. Nothing is
    hidden from the vector condition that the graph condition can see.
    """
    name = {}
    for kind in ("customers", "restaurants", "couriers"):
        for e in world[kind]:
            name[e["id"]] = e["name"]

    docs = []

    for c in world["customers"]:
        docs.append({"id": c["id"], "kind": "customer", "text": (
            f"{c['name']} (id {c['id']}) is a customer living in {c['district']} district, "
            f"joined on {c['joined_at'][:10]}.")})

    for r in world["restaurants"]:
        dishes = [d for d in world["dishes"] if d["restaurant_id"] == r["id"]]
        docs.append({"id": r["id"], "kind": "restaurant", "text": (
            f"{r['name']} (id {r['id']}) is a {r['cuisine']} restaurant in {r['district']} district. "
            f"It serves {len(dishes)} dishes: " + ", ".join(f"{d['name']} ({d['price_jpy']} JPY)" for d in dishes) + ".")})

    for d in world["dishes"]:
        docs.append({"id": d["id"], "kind": "dish", "text": (
            f"{d['name']} (id {d['id']}) is a dish sold by {name[d['restaurant_id']]} "
            f"(id {d['restaurant_id']}) for {d['price_jpy']} JPY.")})

    for k in world["couriers"]:
        events = [e for e in world["courier_status_events"] if e["courier_id"] == k["id"]]
        text = (f"{k['name']} (id {k['id']}) is a courier using a {k['vehicle']}, "
                f"hired on {k['hired_at'][:10]}.")
        for e in events:
            until = f"until {e['valid_to'][:10]}" if e["valid_to"] else "with no end date recorded"
            text += (f" A suspension for {e['reason']} was recorded from "
                     f"{e['valid_from'][:10]} {until}.")
        docs.append({"id": k["id"], "kind": "courier", "text": text})

    for o in world["orders"]:
        delivered = o["delivered_at"][:16].replace("T", " ") if o["delivered_at"] else "never delivered"
        docs.append({"id": o["id"], "kind": "order", "text": (
            f"Order {o['id']} was placed by {name[o['customer_id']]} (id {o['customer_id']}) at "
            f"{name[o['restaurant_id']]} (id {o['restaurant_id']}) and delivered by "
            f"{name[o['courier_id']]} (id {o['courier_id']}). Placed {o['placed_at'][:16].replace('T', ' ')}, "
            f"promised {o['promised_at'][:16].replace('T', ' ')}, delivered {delivered}. "
            f"It was {o['late_minutes']} minutes late"
            f"{' and counts as a late delivery' if o['is_late'] else ''}. "
            f"Status {o['status']}, total {o['total_jpy']} JPY.")})

    for cp in world["complaints"]:
        state = f"resolved on {cp['resolved_at'][:10]}" if cp["resolved_at"] else "still open"
        docs.append({"id": cp["id"], "kind": "complaint", "text": (
            f"Complaint {cp['id']} was filed by {name[cp['customer_id']]} (id {cp['customer_id']}) "
            f"about order {cp['order_id']} at {name[cp['restaurant_id']]} (id {cp['restaurant_id']}), "
            f"delivered by {name[cp['courier_id']]} (id {cp['courier_id']}). "
            f"Reason {cp['reason']}, severity {cp['severity']}, opened {cp['opened_at'][:10]}, {state}.")})

    for p in world["policies"]:
        until = f"until {p['valid_to'][:10]}" if p["valid_to"] else "with no end date (still open-ended)"
        docs.append({"id": p["id"], "kind": "policy", "text": (
            f"Refund policy {p['id']} (version {p['version']}) applies to {p['applies_to_reason']} "
            f"complaints. Valid from {p['valid_from'][:10]} {until}. Rule: {p['rule']}")})

    return docs


def summary(world):
    """Schema + counts only. The LLM-only baseline gets this and nothing else."""
    lines = [
        "FOOD DELIVERY DATASET - SCHEMA AND COUNTS",
        f"Reference time (as of): {world['as_of']}",
        "",
        "Entities:",
        f"  customers   {len(world['customers'])}   fields: id, name, district, joined_at",
        f"  restaurants {len(world['restaurants'])}   fields: id, name, cuisine, district",
        f"  dishes      {len(world['dishes'])}   fields: id, name, restaurant_id, price_jpy",
        f"  couriers    {len(world['couriers'])}   fields: id, name, vehicle, hired_at",
        f"  orders      {len(world['orders'])}  fields: id, customer_id, restaurant_id, courier_id,"
        " placed_at, promised_at, delivered_at, late_minutes, is_late, status, total_jpy",
        f"  complaints  {len(world['complaints'])}   fields: id, order_id, customer_id, restaurant_id,"
        " courier_id, reason, opened_at, resolved_at, severity",
        f"  policies    {len(world['policies'])}    fields: id, applies_to_reason, version, valid_from,"
        " valid_to, rule",
        f"  courier_status_events {len(world['courier_status_events'])}  fields: courier_id, status,"
        " valid_from, valid_to, reason",
        "",
        "Conventions: ids look like C-001 (customer), R-01 (restaurant), D-001 (dish),",
        "K-01 (courier), O-0001 (order), CP-001 (complaint), POL-<REASON>-V<n> (policy).",
        "An order is late when late_minutes > 15. A complaint is open when resolved_at is null.",
    ]
    return "\n".join(lines)


def main():
    rng = random.Random(SEED)
    world = build_world(rng)
    docs = entity_docs(world)

    (OUT / "world.json").write_text(json.dumps(world, indent=2), encoding="utf-8")
    with (OUT / "docs.jsonl").open("w", encoding="utf-8") as fh:
        for d in docs:
            fh.write(json.dumps(d) + "\n")
    (OUT / "world-summary.txt").write_text(summary(world), encoding="utf-8")

    n_entities = sum(len(world[k]) for k in
                     ("customers", "restaurants", "dishes", "couriers", "orders", "complaints", "policies"))
    open_complaints = sum(1 for c in world["complaints"] if not c["resolved_at"])
    suspended = sum(1 for e in world["courier_status_events"] if not e["valid_to"])
    print(f"entities={n_entities} docs={len(docs)} open_complaints={open_complaints} "
          f"currently_suspended_couriers={suspended} seed={SEED} as_of={world['as_of']}")


if __name__ == "__main__":
    main()
