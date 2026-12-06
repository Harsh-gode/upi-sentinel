"""FastAPI scoring service.

Every incoming payment is turned into features (using the shared online
feature store), scored by the model, given a decision (ALLOW / REVIEW / BLOCK)
and explained. Scored payments are kept in memory so the service can also
answer "which fraud rings are active right now?".

Run:  uvicorn sentinel.api:app --port 8000
"""

from __future__ import annotations

import os
import threading
import time
from collections import Counter, deque
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Literal

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

from . import __version__
from .config import TRAIN_DAYS, TRANSACTIONS_CSV
from .features import FeatureStore
from .graph import detect_rings
from .model import FraudModel

LOG_SIZE = int(os.getenv("SENTINEL_LOG_SIZE", "200000"))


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


class Reason(BaseModel):
    feature: str
    reason: str
    value: float
    impact: float


class ScoreResponse(BaseModel):
    txn_id: str | None
    fraud_probability: float
    decision: Literal["ALLOW", "REVIEW", "BLOCK"]
    reasons: list[Reason]
    latency_ms: float


class State:
    def __init__(self):
        self.model: FraudModel | None = None
        self.store = FeatureStore()
        self.lock = threading.Lock()
        self.log: deque = deque(maxlen=LOG_SIZE)
        self.decisions = Counter()
        self.latencies: deque = deque(maxlen=5000)
        self.warmup_txns = 0
        self.rings_cache: dict | None = None


state = State()


def warm_up(csv_path=TRANSACTIONS_CSV, days: int = TRAIN_DAYS):
    """Load account history (the training period) into the feature store so the
    first live transactions already have context, like a production system would."""
    if not os.path.exists(csv_path) or days <= 0:
        return
    df = pd.read_csv(csv_path, parse_dates=["timestamp"])
    cutoff = df["timestamp"].min().normalize() + pd.Timedelta(days=days)
    for txn in df[df["timestamp"] < cutoff].to_dict("records"):
        state.store.update(txn)
        state.warmup_txns += 1


@asynccontextmanager
async def lifespan(_: FastAPI):
    state.model = FraudModel()
    warm_up(os.getenv("SENTINEL_WARMUP_CSV", str(TRANSACTIONS_CSV)),
            int(os.getenv("SENTINEL_WARMUP_DAYS", str(TRAIN_DAYS))))
    yield


app = FastAPI(
    title="UPI Sentinel",
    description="Real-time UPI fraud scoring with explanations and fraud-ring detection",
    version=__version__,
    lifespan=lifespan,
)


@app.get("/health")
def health():
    return {"status": "ok", "model_loaded": state.model is not None,
            "accounts_tracked": len(state.store.accounts), "warmup_txns": state.warmup_txns}


@app.post("/transactions/score", response_model=ScoreResponse)
def score(txn: Transaction):
    t0 = time.perf_counter()
    record = txn.model_dump()
    with state.lock:
        feats = state.store.process(record)
        p = state.model.score(feats)
        decision = state.model.decision(p)
        reasons = state.model.explain(feats) if decision != "ALLOW" else []
        latency = (time.perf_counter() - t0) * 1000
        state.log.append({**record, "score": p, "decision": decision})
        state.decisions[decision] += 1
        state.latencies.append(latency)
        state.rings_cache = None
    return ScoreResponse(txn_id=txn.txn_id, fraud_probability=round(p, 5), decision=decision,
                         reasons=reasons, latency_ms=round(latency, 2))


@app.get("/alerts")
def alerts(limit: int = Query(50, le=1000), decision: Literal["REVIEW", "BLOCK"] | None = None):
    items = [t for t in reversed(state.log) if t["decision"] != "ALLOW"
             and (decision is None or t["decision"] == decision)]
    return [{k: (str(v) if k == "timestamp" else v) for k, v in t.items()} for t in items[:limit]]


@app.get("/stats")
def stats():
    lat = sorted(state.latencies)
    pct = (lambda q: round(lat[min(int(q * len(lat)), len(lat) - 1)], 2)) if lat else (lambda q: None)
    return {"scored": sum(state.decisions.values()), "decisions": dict(state.decisions),
            "latency_ms": {"p50": pct(0.5), "p95": pct(0.95), "p99": pct(0.99)}}


def _rings():
    if state.rings_cache is None:
        if not state.log:
            state.rings_cache = {"rings": [], "roles": {}}
        else:
            df = pd.DataFrame(list(state.log))
            state.rings_cache = detect_rings(df, df["score"], state.model.review_threshold)
    return state.rings_cache


@app.get("/rings")
def rings(limit: int = Query(20, le=200)):
    with state.lock:
        result = _rings()
    return {"count": len(result["rings"]), "rings": result["rings"][:limit]}


@app.get("/accounts/{account_id}")
def account(account_id: str):
    with state.lock:
        st = state.store.accounts.get(account_id)
        if st is None:
            raise HTTPException(404, "unknown account")
        result = _rings()
        ring = next((r["ring_id"] for r in result["rings"] if account_id in r["members"]), None)
        recent = [t for t in state.log if account_id in (t["payer_id"], t["payee_id"])]
    return {
        "account_id": account_id,
        "payments_sent": st.n_out,
        "devices": len(st.devices),
        "cities": sorted(st.cities),
        "distinct_payees": len(st.payees),
        "suspicious_role": result["roles"].get(account_id),
        "ring_id": ring,
        "recent_flagged": sum(1 for t in recent if t["decision"] != "ALLOW"),
        "recent_total": len(recent),
    }
