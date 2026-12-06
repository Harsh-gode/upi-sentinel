"""FastAPI scoring service.

Every incoming payment is turned into features (using the shared online
feature store), scored by the model, given a decision (ALLOW / REVIEW / BLOCK)
and explained. Scored payments are kept in memory so the service can also
answer "which fraud rings are active right now?".

A built-in demo stream replays the held-out test days as live traffic, so the
dashboard can be demonstrated with one click.

Run:  uvicorn sentinel.api:app --port 8000
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections import Counter, deque
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import __version__
from . import db as dbmod
from .config import TRAIN_DAYS, TRANSACTIONS_CSV
from .copilot.knowledge import KnowledgeBase
from .copilot.llm import get_chat_model, llm_config
from .data import load_transactions
from .features import FeatureStore
from .graph import detect_rings
from .model import FraudModel

LOG_SIZE = int(os.getenv("SENTINEL_LOG_SIZE", "200000"))
RINGS_REFRESH_SECONDS = float(os.getenv("SENTINEL_RINGS_REFRESH", "3"))
CORS_ORIGINS = os.getenv("SENTINEL_CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",")


class Transaction(BaseModel):
    txn_id: str | None = None
    timestamp: datetime
    payer_id: str = Field(..., examples=["U00042"])
    payee_id: str = Field(..., examples=["M0123"])
    payee_type: Literal["user", "merchant"]
    amount: float = Field(..., gt=0)
    channel: Literal["qr", "intent", "collect"]
    device_id: str
    city: str
    merchant_category: str | None = ""
    note: str | None = Field("", max_length=200, description="payment remark / collect-request note")


class Reason(BaseModel):
    feature: str
    reason: str
    detail: str = ""
    value: float
    impact: float


class ScoreResponse(BaseModel):
    txn_id: str | None
    fraud_probability: float
    decision: Literal["ALLOW", "REVIEW", "BLOCK"]
    reasons: list[Reason]
    latency_ms: float


class DemoRequest(BaseModel):
    rate: int = Field(60, ge=1, le=2000, description="transactions per second")
    limit: int | None = Field(None, ge=1, description="stop after this many transactions")


class State:
    def __init__(self):
        self.model: FraudModel | None = None
        self.store = FeatureStore()
        self.lock = threading.Lock()
        self.log: deque = deque(maxlen=LOG_SIZE)
        self.decisions = Counter()
        self.amounts = Counter()
        self.latencies: deque = deque(maxlen=5000)
        self.warmup_txns = 0
        self.rings_cache: dict | None = None
        self.rings_cache_at = 0.0
        self.rings_cache_len = -1
        # demo stream
        self.demo_rows: list[dict] = []
        self.demo_pos = 0
        self.demo_thread: threading.Thread | None = None
        self.demo_stop = threading.Event()
        self.demo_rate = 0
        self.demo_errors = 0
        self.demo_last_error: str | None = None
        # database (optional)
        self.engine = None
        self.writer: dbmod.TxnWriter | None = None
        self.pgvector = False
        self.kb: KnowledgeBase | None = None


state = State()


def _load_csv(path) -> pd.DataFrame | None:
    return load_transactions(path) if os.path.exists(path) else None


def warm_up(csv_path=TRANSACTIONS_CSV, days: int = TRAIN_DAYS):
    """Load account history (the training period) into the feature store so live
    transactions already have context, like a production system would. The
    remaining days are queued for the demo stream."""
    df = _load_csv(csv_path)
    if df is None:
        return
    cutoff = df["timestamp"].min().normalize() + pd.Timedelta(days=days)
    for txn in df[df["timestamp"] < cutoff].to_dict("records"):
        state.store.update(txn)
        state.warmup_txns += 1
    cols = ["txn_id", "timestamp", "payer_id", "payee_id", "payee_type", "amount",
            "channel", "device_id", "city", "merchant_category", "note"]
    state.demo_rows = df.loc[df["timestamp"] >= cutoff, cols].to_dict("records")


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.model = FraudModel()
    state.store = FeatureStore(note_model=state.model.note_model)
    state.engine = dbmod.get_engine()
    if state.engine is not None:
        state.pgvector = dbmod.init_schema(state.engine)
        state.writer = dbmod.TxnWriter(state.engine)
    state.kb = KnowledgeBase(state.engine, use_pgvector=state.pgvector)
    warm_up(os.getenv("SENTINEL_WARMUP_CSV", str(TRANSACTIONS_CSV)),
            int(os.getenv("SENTINEL_WARMUP_DAYS", str(TRAIN_DAYS))))
    yield
    state.demo_stop.set()
    if state.writer is not None:
        state.writer.close()


app = FastAPI(
    title="UPI Sentinel",
    description="Real-time UPI fraud scoring with explanations and fraud-ring detection",
    version=__version__,
    lifespan=lifespan,
)
app.add_middleware(CORSMiddleware, allow_origins=CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


def score_record(record: dict) -> dict:
    """Score one payment and record it. Shared by the API endpoint and the demo stream."""
    t0 = time.perf_counter()
    record = {**record, "txn_id": record.get("txn_id") or f"MAN-{uuid.uuid4().hex[:10].upper()}",
              "note": record.get("note") or ""}
    with state.lock:
        feats = state.store.process(record)
        p = state.model.score(feats)
        decision = state.model.decision(p)
        reasons = state.model.explain(feats, note=record["note"]) if decision != "ALLOW" else []
        latency = (time.perf_counter() - t0) * 1000
        entry = {**record, "timestamp": pd.Timestamp(record["timestamp"]),
                 "score": p, "decision": decision, "reasons": reasons}
        state.log.append(entry)
        state.decisions[decision] += 1
        state.amounts[decision] += float(record["amount"])
        state.latencies.append(latency)
    if state.writer is not None:
        state.writer.submit(entry)
    return {"txn_id": record["txn_id"], "fraud_probability": round(p, 5), "decision": decision,
            "reasons": reasons, "latency_ms": round(latency, 2)}


def _public(t: dict) -> dict:
    return {**t, "timestamp": str(t["timestamp"]), "score": round(t["score"], 5)}


@app.get("/health")
def health():
    return {"status": "ok", "model_loaded": state.model is not None,
            "accounts_tracked": len(state.store.accounts), "warmup_txns": state.warmup_txns,
            "database": state.engine is not None, "pgvector": state.pgvector,
            "db_rows_written": state.writer.written if state.writer else 0}


@app.post("/transactions/score", response_model=ScoreResponse)
def score(txn: Transaction):
    return score_record(txn.model_dump())


@app.get("/transactions/{txn_id}")
def transaction(txn_id: str):
    with state.lock:
        hit = next((t for t in reversed(state.log) if t.get("txn_id") == txn_id), None)
    if hit is None:
        raise HTTPException(404, "unknown transaction (only live-scored payments are kept)")
    return _public(hit)


@app.get("/alerts")
def alerts(limit: int = Query(50, le=1000), decision: Literal["REVIEW", "BLOCK"] | None = None):
    with state.lock:
        items = []
        for t in reversed(state.log):
            if t["decision"] != "ALLOW" and (decision is None or t["decision"] == decision):
                items.append(_public(t))
                if len(items) >= limit:
                    break
    return items


@app.get("/stats")
def stats():
    with state.lock:
        lat = sorted(state.latencies)
        last_ts = str(state.log[-1]["timestamp"]) if state.log else None
        decisions = dict(state.decisions)
        amounts = {k: round(v, 2) for k, v in state.amounts.items()}
    pct = (lambda q: round(lat[min(int(q * len(lat)), len(lat) - 1)], 2)) if lat else (lambda q: None)
    return {"scored": sum(decisions.values()), "decisions": decisions, "amounts": amounts,
            "latency_ms": {"p50": pct(0.5), "p95": pct(0.95), "p99": pct(0.99)},
            "last_transaction_time": last_ts}


@app.get("/timeline")
def timeline(bucket_minutes: int = Query(60, ge=1, le=1440), buckets: int = Query(48, le=500)):
    """Decision counts per time bucket (by transaction time), most recent `buckets`."""
    with state.lock:
        if not state.log:
            return []
        df = pd.DataFrame([(t["timestamp"], t["decision"]) for t in state.log], columns=["ts", "decision"])
    df["bucket"] = df["ts"].dt.floor(f"{bucket_minutes}min")
    counts = df.pivot_table(index="bucket", columns="decision", aggfunc="size", fill_value=0)
    counts = counts.reindex(columns=["ALLOW", "REVIEW", "BLOCK"], fill_value=0).tail(buckets)
    return [{"time": str(ts), **{k: int(v) for k, v in row.items()}} for ts, row in counts.iterrows()]


def _rings() -> dict:
    """Ring detection over the scored log, recomputed at most every few seconds."""
    fresh = time.time() - state.rings_cache_at < RINGS_REFRESH_SECONDS
    scored = sum(state.decisions.values())
    if state.rings_cache is not None and (fresh or state.rings_cache_len == scored):
        return state.rings_cache
    with state.lock:
        rows = list(state.log)
        scored = sum(state.decisions.values())
    if rows:
        df = pd.DataFrame(rows)
        result = detect_rings(df, df["score"], state.model.review_threshold)
    else:
        result = {"rings": [], "roles": {}}
    state.rings_cache, state.rings_cache_at, state.rings_cache_len = result, time.time(), scored
    if state.engine is not None and rows:
        try:
            dbmod.save_rings(state.engine, result["rings"])
        except Exception:  # reporting snapshot only - never break the API
            pass
    return result


@app.get("/rings")
def rings(limit: int = Query(20, le=200)):
    result = _rings()
    summary = [{k: v for k, v in r.items() if k != "graph"} for r in result["rings"][:limit]]
    return {"count": len(result["rings"]), "rings": summary}


@app.get("/rings/{ring_id}")
def ring_detail(ring_id: str):
    ring = next((r for r in _rings()["rings"] if r["ring_id"] == ring_id), None)
    if ring is None:
        raise HTTPException(404, "unknown ring")
    return ring


@app.get("/accounts/{account_id}")
def account(account_id: str):
    result = _rings()
    with state.lock:
        st = state.store.accounts.get(account_id)
        if st is None:
            raise HTTPException(404, "unknown account")
        recent = [t for t in state.log if account_id in (t["payer_id"], t["payee_id"])]
        info = {"payments_sent": st.n_out, "devices": len(st.devices), "device_ids": sorted(st.devices)[:10],
                "cities": sorted(st.cities),
                "distinct_payees": len(st.payees)}
    ring = next((r["ring_id"] for r in result["rings"] if account_id in r["members"]), None)
    return {
        "account_id": account_id, **info,
        "suspicious_role": result["roles"].get(account_id),
        "ring_id": ring,
        "recent_flagged": sum(1 for t in recent if t["decision"] != "ALLOW"),
        "recent_total": len(recent),
        "recent": [_public(t) for t in recent[-20:]][::-1],
    }


# ------------------------------------------------------------------ demo stream
def _demo_loop(rate: int, limit: int | None):
    sent = 0
    interval = 1.0 / rate
    next_at = time.perf_counter()
    while not state.demo_stop.is_set() and state.demo_pos < len(state.demo_rows):
        if limit is not None and sent >= limit:
            break
        try:
            score_record(state.demo_rows[state.demo_pos])
        except Exception as exc:  # one bad event must not stop the stream
            state.demo_errors += 1
            state.demo_last_error = repr(exc)
        state.demo_pos += 1
        sent += 1
        next_at += interval
        delay = next_at - time.perf_counter()
        if delay > 0:
            time.sleep(delay)
        else:
            next_at = time.perf_counter()


def _demo_running() -> bool:
    return state.demo_thread is not None and state.demo_thread.is_alive()


@app.get("/demo/status")
def demo_status():
    return {"running": _demo_running(), "rate": state.demo_rate, "sent": state.demo_pos,
            "total": len(state.demo_rows), "errors": state.demo_errors, "last_error": state.demo_last_error}


@app.post("/demo/start")
def demo_start(req: DemoRequest | None = None):
    req = req or DemoRequest()
    if not state.demo_rows:
        raise HTTPException(409, "no demo data - run `make pipeline` first")
    if not _demo_running():
        state.demo_stop.clear()
        state.demo_rate = req.rate
        state.demo_thread = threading.Thread(target=_demo_loop, args=(req.rate, req.limit), daemon=True)
        state.demo_thread.start()
    return demo_status()


@app.post("/demo/stop")
def demo_stop():
    state.demo_stop.set()
    if state.demo_thread is not None:
        state.demo_thread.join(timeout=5)
    return demo_status()


# ------------------------------------------------------------------ SQL analytics
@app.get("/analytics")
def analytics_list():
    return [{"name": n, "description": q["description"]} for n, q in dbmod.list_analytics().items()]


@app.get("/analytics/{name}")
def analytics_run(name: str):
    if state.engine is None:
        raise HTTPException(503, "database not configured - set DATABASE_URL")
    if state.writer is not None:
        state.writer.flush(timeout=5)
    try:
        return {"name": name, "rows": dbmod.run_analytics(state.engine, name)}
    except KeyError:
        raise HTTPException(404, f"unknown report {name}") from None


# ------------------------------------------------------------------ AI copilot
class LocalBackend:
    """Copilot tools reading this process's state directly (no HTTP round-trip)."""

    @staticmethod
    def _safe(fn, *args):
        try:
            return fn(*args)
        except HTTPException:
            return None

    def transaction(self, txn_id):
        return self._safe(transaction, txn_id)

    def account(self, account_id):
        return self._safe(account, account_id)

    def ring(self, ring_id):
        return self._safe(ring_detail, ring_id)

    def rings(self, limit=10):
        return rings(limit)["rings"]

    def alerts(self, limit=10):
        return alerts(limit=limit, decision=None)

    def stats(self):
        return stats()

    def report(self, name):
        if state.engine is None:
            return None
        return self._safe(analytics_run, name)["rows"] if name in dbmod.list_analytics() else None

    def search_playbooks(self, query, k=4):
        return state.kb.search(query, k)


class ReportRequest(BaseModel):
    subject_type: Literal["transaction", "ring"]
    subject_id: str


class AskRequest(BaseModel):
    question: str = Field(..., min_length=3, max_length=1000)


@app.get("/copilot/status")
def copilot_status():
    return {"llm": llm_config(), **(state.kb.info if state.kb else {})}


@app.get("/copilot/search")
def copilot_search(q: str = Query(..., min_length=2), k: int = Query(4, ge=1, le=10)):
    return state.kb.search(q, k)


@app.post("/copilot/report")
def copilot_report(req: ReportRequest):
    from .copilot.report import write_case_report

    try:
        out = write_case_report(LocalBackend(), req.subject_type, req.subject_id, llm=get_chat_model())
    except Exception as exc:  # LLM provider errors etc. -> template report, never a 500
        from .copilot.report import write_case_report as wcr

        out = wcr(LocalBackend(), req.subject_type, req.subject_id, llm=None)
        out["mode"] = f"template (LLM error: {type(exc).__name__})"
    if state.engine is not None:
        try:
            dbmod.save_case_report(state.engine, req.subject_type, req.subject_id, out["mode"], out["report"],
                                   out["sources"])
        except Exception:
            pass
    return out


@app.post("/copilot/ask")
def copilot_ask(req: AskRequest):
    from .copilot.agent import ask

    llm = get_chat_model()
    if llm is None:
        raise HTTPException(503, "The copilot chat needs an LLM. Set GROQ_API_KEY and restart the API.")
    try:
        return ask(LocalBackend(), llm, req.question)
    except Exception as exc:
        raise HTTPException(502, f"LLM call failed: {exc}") from exc
