"""PostgreSQL storage (optional - the API also runs fully in memory).

* Schema in sql/schema.sql: accounts, transactions, fraud_reports, rings,
  ring_members, case_reports, plus reporting views for Power BI / Excel.
* History is bulk-loaded with COPY (fast: ~250k rows in seconds).
* Live scored payments are written by a background thread in batches, so the
  database never slows down scoring.
* Named analytics queries live in sql/analytics/*.sql.

    export DATABASE_URL=postgresql+psycopg://postgres@localhost:5432/sentinel
    python -m sentinel.db init --load
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import re
import threading
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from .config import ACCOUNTS_CSV, ROOT, TRAIN_DAYS

log = logging.getLogger(__name__)
SQL_DIR = ROOT / "sql"
TXN_COLS = ["txn_id", "ts", "payer_id", "payee_id", "payee_type", "amount", "channel", "device_id",
            "city", "merchant_category", "note", "source", "score", "decision", "reasons"]


def database_url() -> str | None:
    url = os.getenv("DATABASE_URL")
    if url and url.startswith("postgresql://"):  # accept plain URLs too
        url = url.replace("postgresql://", "postgresql+psycopg://", 1)
    return url


def get_engine(url: str | None = None) -> Engine | None:
    url = url or database_url()
    return create_engine(url, pool_pre_ping=True, pool_size=5) if url else None


def init_schema(engine: Engine) -> bool:
    """Create tables/views. Returns True if the pgvector extension is available."""
    with engine.begin() as conn:
        conn.exec_driver_sql((SQL_DIR / "schema.sql").read_text())
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
        return True
    except Exception:  # extension not installed on this server
        return False


def has_pgvector(engine: Engine) -> bool:
    with engine.connect() as conn:
        return bool(conn.execute(text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")).first())


# ------------------------------------------------------------------ bulk load
def _copy(engine: Engine, table: str, columns: list[str], rows):
    raw = engine.raw_connection()
    try:
        with raw.cursor() as cur, cur.copy(f"COPY {table} ({', '.join(columns)}) FROM STDIN") as copy:
            for row in rows:
                copy.write_row(row)
        raw.commit()
    finally:
        raw.close()


def load_history(engine: Engine, txns: pd.DataFrame, accounts: pd.DataFrame | None = None,
                 train_days: int = TRAIN_DAYS) -> dict:
    """Load accounts, the training-period payments and all fraud reports (replaces existing data)."""
    with engine.begin() as conn:
        conn.exec_driver_sql("TRUNCATE transactions, fraud_reports, accounts, ring_members, rings, case_reports")

    if accounts is None and ACCOUNTS_CSV.exists():
        accounts = pd.read_csv(ACCOUNTS_CSV, parse_dates=["created_at"])
    if accounts is not None:
        acc = accounts.assign(kind=accounts["account_type"].map(lambda t: "merchant" if t == "merchant" else "user"))
        _copy(engine, "accounts", ["account_id", "account_kind", "home_city", "created_at"],
              acc[["account_id", "kind", "home_city", "created_at"]].itertuples(index=False, name=None))

    cutoff = txns["timestamp"].min().normalize() + pd.Timedelta(days=train_days)
    hist = txns[txns["timestamp"] < cutoff]
    cols = ["txn_id", "timestamp", "payer_id", "payee_id", "payee_type", "amount", "channel",
            "device_id", "city", "merchant_category", "note"]
    _copy(engine, "transactions", TXN_COLS[:11] + ["source"],
          ((*r, "history") for r in hist[cols].itertuples(index=False, name=None)))

    # fraud is confirmed ~2 days after it happens (customer complaint / investigation)
    fraud = txns[txns["is_fraud"] == 1]
    _copy(engine, "fraud_reports", ["txn_id", "fraud_type", "reported_at"],
          zip(fraud["txn_id"], fraud["fraud_type"], fraud["timestamp"] + pd.Timedelta(days=2), strict=True))
    return {"history_transactions": len(hist), "fraud_reports": len(fraud),
            "accounts": 0 if accounts is None else len(accounts)}


# ------------------------------------------------------------------ live writer
UPSERT = text("""
INSERT INTO transactions (txn_id, ts, payer_id, payee_id, payee_type, amount, channel, device_id, city,
                          merchant_category, note, source, score, decision, reasons, scored_at)
VALUES (:txn_id, :ts, :payer_id, :payee_id, :payee_type, :amount, :channel, :device_id, :city,
        :merchant_category, :note, 'live', :score, :decision, CAST(:reasons AS JSONB), now())
ON CONFLICT (txn_id) DO UPDATE SET score = EXCLUDED.score, decision = EXCLUDED.decision,
    reasons = EXCLUDED.reasons, scored_at = EXCLUDED.scored_at, source = 'live'
""")


class TxnWriter:
    """Writes scored payments to Postgres in batches from a background thread."""

    def __init__(self, engine: Engine, batch_size: int = 500, flush_seconds: float = 0.5):
        self.engine = engine
        self.batch_size = batch_size
        self.flush_seconds = flush_seconds
        self.q: queue.Queue = queue.Queue(maxsize=100_000)
        self.written = 0
        self.errors = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def submit(self, record: dict):
        row = {
            "txn_id": record["txn_id"], "ts": pd.Timestamp(record["timestamp"]).to_pydatetime(),
            "payer_id": record["payer_id"], "payee_id": record["payee_id"], "payee_type": record["payee_type"],
            "amount": float(record["amount"]), "channel": record["channel"], "device_id": record["device_id"],
            "city": record.get("city"), "merchant_category": record.get("merchant_category") or "",
            "note": record.get("note") or "", "score": float(record["score"]), "decision": record["decision"],
            "reasons": json.dumps(record.get("reasons") or []),
        }
        try:
            self.q.put_nowait(row)
        except queue.Full:
            self.errors += 1

    def _flush(self, batch: list[dict]):
        try:
            with self.engine.begin() as conn:
                conn.execute(UPSERT, batch)
            self.written += len(batch)
        except Exception as exc:
            self.errors += len(batch)
            log.warning("db write failed: %s", exc)

    def _run(self):
        while not self._stop.is_set() or not self.q.empty():
            batch = []
            try:
                batch.append(self.q.get(timeout=self.flush_seconds))
                while len(batch) < self.batch_size:
                    batch.append(self.q.get_nowait())
            except queue.Empty:
                pass
            if batch:
                self._flush(batch)

    def flush(self, timeout: float = 10.0):
        """Block until everything queued so far is written (used by tests / shutdown)."""
        import time

        end = time.time() + timeout
        while not self.q.empty() and time.time() < end:
            time.sleep(0.05)
        time.sleep(self.flush_seconds + 0.1)

    def close(self):
        self._stop.set()
        self._thread.join(timeout=10)


def save_rings(engine: Engine, rings: list[dict]):
    with engine.begin() as conn:
        conn.exec_driver_sql("DELETE FROM rings")
        if not rings:
            return
        conn.execute(text("""
            INSERT INTO rings (ring_id, pattern, size, victims, suspicious_amount, first_seen, last_seen)
            VALUES (:ring_id, :pattern, :size, :victims, :suspicious_amount, :first_seen, :last_seen)"""),
                     [{k: r[k] for k in ("ring_id", "pattern", "size", "victims", "suspicious_amount")}
                      | {"first_seen": r["first_seen"], "last_seen": r["last_seen"]} for r in rings])
        conn.execute(text("INSERT INTO ring_members (ring_id, account_id, role) VALUES (:ring_id, :account_id, :role)"),
                     [{"ring_id": r["ring_id"], "account_id": m, "role": role}
                      for r in rings for m, role in r["roles"].items()])


def save_case_report(engine: Engine, subject_type: str, subject_id: str, mode: str, report: str, sources: list):
    with engine.begin() as conn:
        conn.execute(text("""INSERT INTO case_reports (subject_type, subject_id, mode, report, sources)
                             VALUES (:t, :i, :m, :r, CAST(:s AS JSONB))"""),
                     {"t": subject_type, "i": subject_id, "m": mode, "r": report, "s": json.dumps(sources)})


# ------------------------------------------------------------------ analytics
def list_analytics() -> dict[str, dict]:
    """Named queries from sql/analytics/*.sql (header lines: `-- name:` and `-- description:`)."""
    out = {}
    for path in sorted((SQL_DIR / "analytics").glob("*.sql")):
        sql = path.read_text()
        name = re.search(r"--\s*name:\s*(\S+)", sql)
        desc = re.search(r"--\s*description:\s*(.+)", sql)
        out[name.group(1) if name else path.stem] = {"description": desc.group(1).strip() if desc else "",
                                                     "path": Path(path)}
    return out


def run_analytics(engine: Engine, name: str) -> list[dict]:
    queries = list_analytics()
    if name not in queries:
        raise KeyError(name)
    with engine.connect() as conn:
        df = pd.read_sql(text(queries[name]["path"].read_text()), conn)
    return json.loads(df.to_json(orient="records", date_format="iso"))


def main():
    from .data import load_transactions

    ap = argparse.ArgumentParser(description="Set up the UPI Sentinel database")
    ap.add_argument("command", choices=["init"])
    ap.add_argument("--load", action="store_true", help="also load history + fraud reports from data/")
    args = ap.parse_args()
    engine = get_engine()
    if engine is None:
        raise SystemExit("Set DATABASE_URL, e.g. postgresql+psycopg://postgres@localhost:5432/sentinel")
    vector = init_schema(engine)
    print(f"Schema ready (pgvector {'available' if vector else 'NOT available - RAG will search in memory'})")
    if args.load:
        print(load_history(engine, load_transactions()))


if __name__ == "__main__":
    main()
