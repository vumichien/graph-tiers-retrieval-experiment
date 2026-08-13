"""Derive the 30-question evaluation set, with gold answers computed from world.json.

Question wording is hand-written; every gold answer is computed here from the
same structured world the conditions retrieve over, so the key cannot drift away
from the data. Instances are chosen only when the answer is unambiguous (single
maximum, non-empty list), and the script asserts that before writing.

Four types:
  hop1        one edge away                                        5 questions
  multihop    two or three edges away                              5
  aggregate   needs the schema (types, definitions) to be countable 5
  state       correct only if you know what is valid AS OF the      15
              reference time

Q01-Q20 are the original set and must not change - the published run scored
exactly those. Q21-Q30 widen the state type only, so the state cell rests on 15
questions instead of 5; they are appended, never interleaved.
"""

import json
from collections import Counter
from datetime import datetime
from pathlib import Path

OUT = Path(__file__).parent
WORLD = json.loads((OUT / "world.json").read_text(encoding="utf-8"))
AS_OF = datetime.fromisoformat(WORLD["as_of"])

ORDERS = WORLD["orders"]
COMPLAINTS = WORLD["complaints"]
RESTAURANTS = WORLD["restaurants"]
COURIERS = WORLD["couriers"]
POLICIES = WORLD["policies"]
EVENTS = WORLD["courier_status_events"]
DISHES = WORLD["dishes"]


def dt(value):
    return datetime.fromisoformat(value) if value else None


def is_open(complaint):
    return complaint["resolved_at"] is None or dt(complaint["resolved_at"]) > AS_OF


def currently_suspended():
    out = set()
    for e in EVENTS:
        if e["status"] != "suspended":
            continue
        if dt(e["valid_from"]) <= AS_OF and (e["valid_to"] is None or dt(e["valid_to"]) > AS_OF):
            out.add(e["courier_id"])
    return out


def policy_in_effect(reason):
    for p in POLICIES:
        if p["applies_to_reason"] != reason:
            continue
        if dt(p["valid_from"]) <= AS_OF and (p["valid_to"] is None or dt(p["valid_to"]) > AS_OF):
            return p["id"]
    raise AssertionError(f"no policy in effect for {reason}")


def unique_max(counter):
    """Return the single argmax, or None when the top is tied (unusable as gold)."""
    if not counter:
        return None
    ranked = counter.most_common()
    if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
        return None
    return ranked[0][0]


def pick(seq, predicate):
    for item in seq:
        if predicate(item):
            return item
    raise AssertionError("no instance satisfies the predicate")


questions = []


def add(qid, qtype, text, answer, answer_kind, note):
    questions.append({
        "id": qid, "type": qtype, "question": text,
        "gold": answer, "answer_kind": answer_kind, "gold_note": note,
    })


# ---------------------------------------------------------------- type 1: hop1
o1 = pick(ORDERS, lambda o: o["status"] == "delivered" and o["is_late"])
add("Q01", "hop1", f"Which courier delivered order {o1['id']}? Answer with the courier id.",
    o1["courier_id"], "id", "order.courier_id")

d1 = DISHES[7]
add("Q02", "hop1", f"Which restaurant sells dish {d1['id']}? Answer with the restaurant id.",
    d1["restaurant_id"], "id", "dish.restaurant_id")

o2 = pick(ORDERS, lambda o: o["status"] == "refunded")
add("Q03", "hop1", f"What is the status of order {o2['id']}? Answer with one word.",
    o2["status"], "text", "order.status")

cp1 = COMPLAINTS[3]
add("Q04", "hop1", f"Which customer filed complaint {cp1['id']}? Answer with the customer id.",
    cp1["customer_id"], "id", "complaint.customer_id")

o3 = pick(ORDERS, lambda o: o["late_minutes"] in (25, 35, 50) and o["status"] == "delivered")
add("Q05", "hop1", f"How many minutes late was order {o3['id']}? Answer with a number.",
    o3["late_minutes"], "number", "order.late_minutes")

# ------------------------------------------------------------ type 2: multihop
cp2 = pick(COMPLAINTS, lambda c: True)
add("Q06", "multihop",
    f"Which courier delivered the order that complaint {cp2['id']} is about? Answer with the courier id.",
    cp2["courier_id"], "id", "complaint -> order -> courier")

target_courier = None
for cand in COURIERS:
    served = Counter(o["restaurant_id"] for o in ORDERS if o["courier_id"] == cand["id"])
    if unique_max(served):
        target_courier = cand
        break
o4 = pick(ORDERS, lambda o: o["courier_id"] == target_courier["id"])
gold_rest = unique_max(Counter(o["restaurant_id"] for o in ORDERS if o["courier_id"] == target_courier["id"]))
add("Q07", "multihop",
    f"Take the courier who delivered order {o4['id']}. Which restaurant have they delivered the most "
    f"orders for? Answer with the restaurant id.",
    gold_rest, "id", "order -> courier -> orders -> argmax restaurant")

rest_with_complaints = pick(RESTAURANTS,
                            lambda r: 2 <= len({c["customer_id"] for c in COMPLAINTS
                                                if c["restaurant_id"] == r["id"]}) <= 4)
gold_customers = sorted({c["customer_id"] for c in COMPLAINTS
                         if c["restaurant_id"] == rest_with_complaints["id"]})
add("Q08", "multihop",
    f"Which customers have filed a complaint about {rest_with_complaints['id']}? "
    f"Answer with customer ids separated by commas.",
    gold_customers, "id_list", "restaurant -> complaints -> customers")

cust_multi = pick(WORLD["customers"],
                  lambda c: 2 <= len({o["restaurant_id"] for o in ORDERS
                                      if o["customer_id"] == c["id"]}) <= 5)
gold_rests = sorted({o["restaurant_id"] for o in ORDERS if o["customer_id"] == cust_multi["id"]})
add("Q09", "multihop",
    f"Which restaurants has customer {cust_multi['id']} ordered from? "
    f"Answer with restaurant ids separated by commas.",
    gold_rests, "id_list", "customer -> orders -> restaurants")

cust_complainer = pick(WORLD["customers"],
                       lambda c: 1 <= len({cp["courier_id"] for cp in COMPLAINTS
                                           if cp["customer_id"] == c["id"]}) <= 3)
gold_couriers = sorted({cp["courier_id"] for cp in COMPLAINTS
                        if cp["customer_id"] == cust_complainer["id"]})
add("Q10", "multihop",
    f"Which couriers delivered the orders that customer {cust_complainer['id']} complained about? "
    f"Answer with courier ids separated by commas.",
    gold_couriers, "id_list", "customer -> complaints -> couriers")

# ----------------------------------------------------------- type 3: aggregate
late_counts = Counter(o["courier_id"] for o in ORDERS if o["is_late"])
k_busy = late_counts.most_common(1)[0][0]
add("Q11", "aggregate",
    f"How many late deliveries does courier {k_busy} have? An order is late when late_minutes is "
    f"greater than 15 and the order was not cancelled. Answer with a number.",
    late_counts[k_busy], "number", "count orders where courier=K, is_late")

multi_complaint_rests = {r["id"] for r in RESTAURANTS
                         if sum(1 for c in COMPLAINTS if c["restaurant_id"] == r["id"]) > 1}
late_at_those = Counter(o["courier_id"] for o in ORDERS
                        if o["is_late"] and o["restaurant_id"] in multi_complaint_rests)
gold_worst = unique_max(late_at_those)
assert gold_worst, "tied argmax for Q12"
add("Q12", "aggregate",
    "Among restaurants that have more than one complaint, which courier has the most late deliveries? "
    "Answer with the courier id.",
    gold_worst, "id", "restaurants with >1 complaint -> late orders -> argmax courier")

add("Q13", "aggregate",
    "How many restaurants have more than 2 complaints in total? Answer with a number.",
    sum(1 for r in RESTAURANTS if sum(1 for c in COMPLAINTS if c["restaurant_id"] == r["id"]) > 2),
    "number", "count restaurants with complaint count > 2")

rest_refund = pick(RESTAURANTS,
                   lambda r: sum(1 for o in ORDERS
                                 if o["restaurant_id"] == r["id"] and o["status"] == "refunded") >= 2)
add("Q14", "aggregate",
    f"What is the total JPY value of refunded orders at restaurant {rest_refund['id']}? "
    f"Answer with a number.",
    sum(o["total_jpy"] for o in ORDERS
        if o["restaurant_id"] == rest_refund["id"] and o["status"] == "refunded"),
    "number", "sum total_jpy where restaurant, status=refunded")

district = "Kita"
kita_rests = {r["id"] for r in RESTAURANTS if r["district"] == district}
add("Q15", "aggregate",
    f"How many distinct couriers have at least one late delivery at a restaurant in {district} district? "
    f"Answer with a number.",
    len({o["courier_id"] for o in ORDERS if o["is_late"] and o["restaurant_id"] in kita_rests}),
    "number", "distinct couriers with late order at Kita restaurants")

# --------------------------------------------------------------- type 4: state
add("Q16", "state",
    "Which refund policy is currently in effect for missing_item complaints, as of the reference time "
    "2026-06-01? Answer with the policy id.",
    policy_in_effect("missing_item"), "id", "policy valid_from <= AS_OF < valid_to")

rest_open = pick(RESTAURANTS,
                 lambda r: sum(1 for c in COMPLAINTS if c["restaurant_id"] == r["id"] and is_open(c)) >= 2
                 and sum(1 for c in COMPLAINTS if c["restaurant_id"] == r["id"] and not is_open(c)) >= 1)
add("Q17", "state",
    f"How many complaints about restaurant {rest_open['id']} are still open as of 2026-06-01? "
    f"A complaint is open when it has no resolution date. Answer with a number.",
    sum(1 for c in COMPLAINTS if c["restaurant_id"] == rest_open["id"] and is_open(c)),
    "number", "count complaints where restaurant, resolved_at is null at AS_OF")

susp = currently_suspended()
add("Q18", "state",
    "Which couriers are currently suspended as of 2026-06-01? Answer with courier ids separated by commas.",
    sorted(susp), "id_list", "suspension events active at AS_OF")

rest_pool = pick(RESTAURANTS,
                 lambda r: len({o["courier_id"] for o in ORDERS if o["restaurant_id"] == r["id"]} & susp) >= 1)
served = {o["courier_id"] for o in ORDERS if o["restaurant_id"] == rest_pool["id"]}
add("Q19", "state",
    f"Among the couriers who have delivered orders for restaurant {rest_pool['id']}, which ones are "
    f"currently able to take a delivery (that is, not suspended as of 2026-06-01)? "
    f"Answer with courier ids separated by commas.",
    sorted(served - susp), "id_list", "restaurant -> couriers, minus suspended at AS_OF")

cp_late = pick(COMPLAINTS, lambda c: c["reason"] == "late_delivery" and is_open(c))
add("Q20", "state",
    f"Under the refund policy currently in effect as of 2026-06-01, which policy applies to complaint "
    f"{cp_late['id']}? Answer with the policy id.",
    policy_in_effect(cp_late["reason"]), "id", "complaint.reason -> policy valid at AS_OF")


# ------------------------------------------- type 4 continued: state (widening)
# Ten more state/policy questions so the tier-3 result does not rest on one
# flipped answer. Same world, same reference time, same gold-from-code rule.

def policy_superseded(reason):
    """The version of a reason's policy that has already expired at AS_OF."""
    expired = [p["id"] for p in POLICIES if p["applies_to_reason"] == reason
               and p["valid_to"] and dt(p["valid_to"]) <= AS_OF]
    assert len(expired) == 1, (reason, expired)
    return expired[0]


def policy_at(reason, when):
    """The policy in force at an arbitrary moment - not necessarily AS_OF."""
    for p in POLICIES:
        if p["applies_to_reason"] != reason:
            continue
        if dt(p["valid_from"]) <= when and (p["valid_to"] is None or dt(p["valid_to"]) > when):
            return p["id"]
    raise AssertionError(f"no policy in force for {reason} at {when}")


add("Q21", "state",
    "Which refund policy version for late_delivery complaints is no longer in effect as of "
    "2026-06-01? Answer with the policy id.",
    policy_superseded("late_delivery"), "id", "policy with valid_to <= AS_OF")

cp_before_change = pick(
    COMPLAINTS,
    lambda c: c["reason"] == "missing_item"
    and dt(c["opened_at"]) < dt(pick(POLICIES, lambda p: p["id"] == "POL-MISSING-V2")["valid_from"]))
add("Q22", "state",
    f"Which refund policy was in effect on the day complaint {cp_before_change['id']} was opened? "
    f"Answer with the policy id.",
    policy_at(cp_before_change["reason"], dt(cp_before_change["opened_at"])), "id",
    "policy valid at complaint.opened_at, not at AS_OF")

k_lifted = pick(EVENTS, lambda e: e["status"] == "suspended"
                and e["valid_to"] and dt(e["valid_to"]) <= AS_OF)["courier_id"]
add("Q23", "state",
    f"Is courier {k_lifted} currently suspended as of 2026-06-01? Answer yes or no.",
    "no", "text", "suspension exists but valid_to <= AS_OF")

add("Q24", "state",
    "How many couriers are currently able to take a delivery (that is, not suspended) as of "
    "2026-06-01? Answer with a number.",
    len(COURIERS) - len(susp), "number", "courier count minus suspensions active at AS_OF")

rest_susp = pick(RESTAURANTS,
                 lambda r: r["id"] != rest_pool["id"]
                 and len({o["courier_id"] for o in ORDERS if o["restaurant_id"] == r["id"]} & susp) >= 2)
add("Q25", "state",
    f"Which couriers who have delivered orders for restaurant {rest_susp['id']} are currently "
    f"suspended as of 2026-06-01? Answer with courier ids separated by commas.",
    sorted({o["courier_id"] for o in ORDERS if o["restaurant_id"] == rest_susp["id"]} & susp),
    "id_list", "restaurant -> couriers, intersect suspended at AS_OF")

open_by_courier = Counter(c["courier_id"] for c in COMPLAINTS if is_open(c))
k_most_open = unique_max(open_by_courier)
assert k_most_open, "tied argmax for Q26"
add("Q26", "state",
    f"How many complaints about courier {k_most_open} are still open as of 2026-06-01? "
    f"A complaint is open when it has no resolution date. Answer with a number.",
    open_by_courier[k_most_open], "number", "count open complaints where courier at AS_OF")

open_by_restaurant = Counter(c["restaurant_id"] for c in COMPLAINTS if is_open(c))
rest_most_open = unique_max(open_by_restaurant)
assert rest_most_open, "tied argmax for Q27"
add("Q27", "state",
    "Which restaurant has the most complaints that are still open as of 2026-06-01? "
    "Answer with the restaurant id.",
    rest_most_open, "id", "argmax open complaints per restaurant at AS_OF")

single_version = [r for r in sorted({p["applies_to_reason"] for p in POLICIES})
                  if len([p for p in POLICIES if p["applies_to_reason"] == r]) == 1]
assert len(single_version) == 1, single_version
add("Q28", "state",
    "Which complaint reason is still governed by its first refund policy version as of 2026-06-01, "
    "because that policy has never been superseded? Answer with the reason.",
    single_version[0], "text", "reason with exactly one policy version, valid_to null")

rest_avail = pick(RESTAURANTS,
                  lambda r: r["id"] not in (rest_pool["id"], rest_susp["id"])
                  and len({o["courier_id"] for o in ORDERS if o["restaurant_id"] == r["id"]} & susp) >= 1)
add("Q29", "state",
    f"Among the couriers who have delivered orders for restaurant {rest_avail['id']}, which ones are "
    f"currently able to take a delivery as of 2026-06-01? Answer with courier ids separated by commas.",
    sorted({o["courier_id"] for o in ORDERS if o["restaurant_id"] == rest_avail["id"]} - susp),
    "id_list", "restaurant -> couriers, minus suspended at AS_OF")

active_events = [e for e in EVENTS if e["status"] == "suspended" and e["courier_id"] in susp]
newest = max(active_events, key=lambda e: dt(e["valid_from"]))
assert sum(1 for e in active_events if e["valid_from"] == newest["valid_from"]) == 1, "tied Q30"
add("Q30", "state",
    "Of the suspensions that are still in force as of 2026-06-01, which one started most recently? "
    "Answer with the courier id.",
    newest["courier_id"], "id", "argmax valid_from among suspensions active at AS_OF")


def main():
    assert len(questions) == 30, len(questions)
    for q in questions:
        assert q["gold"] not in (None, [], ""), q["id"]
        if q["answer_kind"] == "id_list":
            assert len(q["gold"]) >= 1, q["id"]
    (OUT / "questions.json").write_text(json.dumps(questions, indent=2), encoding="utf-8")
    by_type = Counter(q["type"] for q in questions)
    print("wrote questions.json", dict(by_type))
    for q in questions:
        print(f"  {q['id']} [{q['type']:9}] gold={q['gold']}")


if __name__ == "__main__":
    main()
