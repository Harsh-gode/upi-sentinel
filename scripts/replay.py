"""Stream the held-out test days into the running API, like live UPI traffic.

    python scripts/replay.py --url http://localhost:8000 --limit 20000

Reports throughput, latency, decisions and how much of the fraud was caught.
"""

import argparse
import sys
import time
from pathlib import Path

import httpx
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from sentinel.config import TRAIN_DAYS, TRANSACTIONS_CSV  # noqa: E402

FIELDS = ["txn_id", "timestamp", "payer_id", "payee_id", "payee_type", "amount",
          "channel", "device_id", "city", "merchant_category"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--limit", type=int, default=20000)
    args = ap.parse_args()

    df = pd.read_csv(TRANSACTIONS_CSV, parse_dates=["timestamp"]).fillna({"merchant_category": ""})
    cutoff = df["timestamp"].min().normalize() + pd.Timedelta(days=TRAIN_DAYS)
    live = df[df["timestamp"] >= cutoff].head(args.limit)

    results = []
    t0 = time.time()
    with httpx.Client(base_url=args.url, timeout=30) as client:
        for i, row in enumerate(live[FIELDS].to_dict("records")):
            row["timestamp"] = row["timestamp"].isoformat()
            r = client.post("/transactions/score", json=row).json()
            results.append(r["decision"])
            if (i + 1) % 5000 == 0:
                print(f"  {i + 1:,} transactions streamed...")
        elapsed = time.time() - t0
        stats = client.get("/stats").json()
        rings = client.get("/rings", params={"limit": 3}).json()

    live = live.assign(decision=results)
    fraud = live[live["is_fraud"] == 1]
    flagged = live[live["decision"] != "ALLOW"]
    print(f"\nStreamed {len(live):,} transactions in {elapsed:.1f}s "
          f"({len(live) / elapsed:.0f} txn/s over HTTP)")
    print(f"Server latency: {stats['latency_ms']}")
    print(f"Decisions: {stats['decisions']}")
    print(f"Fraud caught (REVIEW or BLOCK): {(fraud['decision'] != 'ALLOW').mean():.1%} "
          f"of {len(fraud)} fraud txns")
    print(f"Precision of alerts: {flagged['is_fraud'].mean():.1%}")
    print(f"Fraud rings detected so far: {rings['count']}")
    for r in rings["rings"]:
        print(f"  {r['ring_id']}: {r['size']} accounts, {r['victims']} victims, "
              f"Rs {r['suspicious_amount']:,.0f}, pattern={r['pattern']}")


if __name__ == "__main__":
    main()
