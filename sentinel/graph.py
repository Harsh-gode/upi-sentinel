"""Graph intelligence: find fraud rings, not just fraudulent transactions.

A transaction model scores payments one at a time. Organised fraud is a
*network*: many victims pay a handful of mule accounts, mules pass money
between themselves, everything ends up in a cash-out account, and mules often
share phones. This module turns scored transactions into a graph and pulls out
those structures.

Steps
1. Suspicious money edges: payments the model scored at or above the review
   threshold (payer -> payee).
2. Roles: accounts that only *send* suspicious money are likely victims;
   accounts that *receive and forward* it are mules; accounts that only
   receive are likely cash-out points. A mule/cash-out needs corroboration:
   several suspicious payments in, a phone shared with another suspect, being
   part of a money loop, or receiving money from a confirmed mule.
3. Rings: connected groups of mules / cash-outs, linked by suspicious money
   edges or by a shared device.
4. Loops: directed cycles inside a ring (A -> B -> C -> A) flag money cycling.
"""

from __future__ import annotations

import json
from collections import defaultdict

import networkx as nx
import pandas as pd


def assign_roles(sus: pd.DataFrame) -> dict[str, str]:
    sent = sus.groupby("payer_id")["amount"].sum()
    recv = sus.groupby("payee_id")["amount"].sum()
    roles = {}
    for acc in set(sent.index) | set(recv.index):
        s, r = sent.get(acc, 0.0), recv.get(acc, 0.0)
        if r == 0:
            roles[acc] = "victim"
        elif s == 0:
            roles[acc] = "cashout"
        else:
            roles[acc] = "mule"
    return roles


def detect_rings(txns: pd.DataFrame, scores, threshold: float, min_size: int = 3,
                 min_evidence: int = 2, max_victims_drawn: int = 25) -> dict:
    """Return detected rings plus per-account roles.

    txns    - transactions with payer_id, payee_id, payee_type, amount, device_id, timestamp
    scores  - fraud probability for each row of txns
    """
    df = txns.assign(score=list(scores))
    sus = df[df["score"] >= threshold]
    roles = assign_roles(sus)
    candidates = {a for a, r in roles.items() if r in ("mule", "cashout")}

    # Require corroboration: one flagged payment in and one out is common for
    # genuine users (false positives). Keep an account only if it received
    # several suspicious payments, or shares a phone with another candidate.
    in_counts = sus.groupby("payee_id").size()
    cand_devices = df[df["payer_id"].isin(candidates)].groupby("device_id")["payer_id"].nunique()
    shared_devs = set(cand_devices[cand_devices > 1].index)
    on_shared = set(df[df["device_id"].isin(shared_devs) & df["payer_id"].isin(candidates)]["payer_id"])
    sus_cand = sus[sus["payer_id"].isin(candidates) & sus["payee_id"].isin(candidates)]
    cand_graph = nx.DiGraph(list(zip(sus_cand["payer_id"], sus_cand["payee_id"], strict=True)))
    in_cycle = {n for c in nx.simple_cycles(cand_graph, length_bound=5) if len(c) >= 3 for n in c}
    core = {a for a in candidates
            if in_counts.get(a, 0) >= min_evidence or a in on_shared or a in in_cycle}
    # money flowing out of a confirmed mule corroborates the receiver (cash-out)
    core |= set(sus_cand[sus_cand["payer_id"].isin(core)]["payee_id"])
    for a in candidates - core:
        roles[a] = "unconfirmed"

    g = nx.Graph()
    g.add_nodes_from(core)
    for row in sus.itertuples():
        if row.payer_id in core and row.payee_id in core:
            g.add_edge(row.payer_id, row.payee_id, kind="money")

    # shared-device links between core accounts
    dev_users = df[df["payer_id"].isin(core)].groupby("device_id")["payer_id"].unique()
    for accounts in dev_users:
        accounts = list(accounts)
        for a, b in zip(accounts, accounts[1:], strict=False):
            g.add_edge(a, b, kind="device")

    directed = nx.DiGraph()
    for row in sus.itertuples():
        if row.payer_id in core and row.payee_id in core:
            directed.add_edge(row.payer_id, row.payee_id)

    victims_of = defaultdict(set)
    for row in sus.itertuples():
        if roles.get(row.payer_id) == "victim" and row.payee_id in core:
            victims_of[row.payee_id].add(row.payer_id)

    rings = []
    for comp in nx.connected_components(g):
        if len(comp) < min_size:
            continue
        members = sorted(comp)
        inner = sus[sus["payee_id"].isin(comp)]
        victims = set().union(*(victims_of[m] for m in members))
        sub = directed.subgraph(members)
        cycles = [c for c in nx.simple_cycles(sub, length_bound=5) if len(c) >= 3]
        recv = inner.groupby("payee_id")["amount"].sum()

        # nodes + links for drawing the ring (victims capped to keep it readable)
        shown_victims = set(sorted(victims)[:max_victims_drawn])
        flows = inner[inner["payer_id"].isin(comp | shown_victims)]
        money = flows.groupby(["payer_id", "payee_id"])["amount"].agg(total="sum", n="count").reset_index()
        links = [{"source": r.payer_id, "target": r.payee_id, "kind": "money",
                  "amount": round(float(r.total), 2), "count": int(r.n)} for r in money.itertuples()]
        links += [{"source": a, "target": b, "kind": "device", "amount": 0.0, "count": 0}
                  for a, b, d in g.subgraph(members).edges(data=True) if d["kind"] == "device"]
        nodes = [{"id": m, "role": roles[m], "received": round(float(recv.get(m, 0.0)), 2)} for m in members]
        nodes += [{"id": v, "role": "victim", "received": 0.0} for v in sorted(shown_victims)]

        rings.append({
            "members": members,
            "size": len(members),
            "roles": {m: roles[m] for m in members},
            "victims": len(victims),
            "victim_ids": sorted(victims)[:50],
            "suspicious_amount": round(float(inner["amount"].sum()), 2),
            "top_receiver": str(recv.idxmax()) if len(recv) else None,
            "cycles": cycles[:10],
            "pattern": "money_cycling" if cycles and not victims else "mule_network",
            "device_links": sum(1 for _, _, d in g.subgraph(members).edges(data=True) if d["kind"] == "device"),
            "first_seen": str(inner["timestamp"].min()),
            "last_seen": str(inner["timestamp"].max()),
            "graph": {"nodes": nodes, "links": links},
        })
    rings.sort(key=lambda r: -r["suspicious_amount"])
    for i, r in enumerate(rings):
        r["ring_id"] = f"R{i + 1:03d}"
    return {"rings": rings, "roles": roles}


def evaluate_rings(result: dict, accounts: pd.DataFrame) -> dict:
    """Compare detected ring members against the simulator's ground truth."""
    truth = accounts[accounts["account_type"].isin(["mule", "cashout", "cycler"])]
    true_ring = dict(zip(truth["account_id"], truth["ring_id"], strict=True))
    detected = {m for r in result["rings"] for m in r["members"]}
    tp = len(detected & set(true_ring))

    purities, found = [], set()
    for r in result["rings"]:
        labels = [true_ring.get(m, "legit") for m in r["members"]]
        top = max(set(labels), key=labels.count)
        purities.append(labels.count(top) / len(labels))
        if top != "legit":
            found.add(top)
    return {
        "rings_detected": len(result["rings"]),
        "true_rings": int(truth["ring_id"].nunique()),
        "true_rings_found": len(found),
        "fraud_account_precision": round(tp / len(detected), 4) if detected else 0.0,
        "fraud_account_recall": round(tp / len(true_ring), 4),
        "mean_ring_purity": round(sum(purities) / len(purities), 4) if purities else 0.0,
    }


def main():
    import xgboost as xgb

    from .config import ACCOUNTS_CSV, METRICS_PATH, RINGS_PATH
    from .data import load_transactions
    from .features import FeatureStore, build_feature_matrix
    from .model import FraudModel, time_split

    df = load_transactions()
    accounts = pd.read_csv(ACCOUNTS_CSV)
    model = FraudModel()
    X, _ = build_feature_matrix(df, FeatureStore(note_model=model.note_model))
    _, _, test = time_split(df)
    scores = model.booster.predict(xgb.DMatrix(X[test][model.features].to_numpy(dtype="float32"),
                                               feature_names=model.features))
    test_df = df[test]
    result = detect_rings(test_df, scores, model.review_threshold)

    # only judge against accounts that were actually active in the test window
    active = set(test_df["payer_id"]) | set(test_df["payee_id"])
    metrics = evaluate_rings(result, accounts[accounts["account_id"].isin(active)])
    print(json.dumps(metrics, indent=2))
    for r in result["rings"][:5]:
        print(r["ring_id"], r["pattern"], "size", r["size"], "victims", r["victims"],
              "amount", r["suspicious_amount"], "cycles", len(r["cycles"]))

    RINGS_PATH.write_text(json.dumps([{k: v for k, v in r.items() if k != "graph"} for r in result["rings"]],
                                     indent=2, default=str))
    all_metrics = json.loads(METRICS_PATH.read_text())
    all_metrics["ring_detection"] = metrics
    METRICS_PATH.write_text(json.dumps(all_metrics, indent=2))


if __name__ == "__main__":
    main()
