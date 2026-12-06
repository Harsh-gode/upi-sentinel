"""PostgreSQL tests. Run only when TEST_DATABASE_URL points at a disposable database."""

import os

import pandas as pd
import pytest

from sentinel import db
from sentinel.config import SimConfig
from sentinel.simulator import Simulator

URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="set TEST_DATABASE_URL to run database tests")


@pytest.fixture(scope="module")
def engine():
    eng = db.get_engine(URL)
    db.init_schema(eng)
    txns, accounts = Simulator(SimConfig(n_users=400, n_merchants=60, days=8,
                                         n_ato_victims=20, n_collect_scams=20)).run()
    db.load_history(eng, txns, accounts, train_days=5)
    yield eng
    eng.dispose()


def test_history_and_reports_loaded(engine):
    with engine.connect() as conn:
        hist = conn.exec_driver_sql("SELECT count(*) FROM transactions WHERE source = 'history'").scalar()
        reports = conn.exec_driver_sql("SELECT count(*) FROM fraud_reports").scalar()
    assert hist > 1000 and reports > 10


def test_writer_upserts_live_payments(engine):
    writer = db.TxnWriter(engine, flush_seconds=0.1)
    rec = {"txn_id": "TEST-1", "timestamp": "2026-11-30 10:00:00", "payer_id": "U1", "payee_id": "X1",
           "payee_type": "user", "amount": 999.0, "channel": "collect", "device_id": "D1", "city": "Pune",
           "note": "kyc update charges", "score": 0.9, "decision": "BLOCK",
           "reasons": [{"reason": "scam-like payment note"}]}
    writer.submit(rec)
    writer.submit({**rec, "score": 0.95})  # same id again -> updated, not duplicated
    writer.flush()
    writer.close()
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT score, decision, reasons FROM transactions WHERE txn_id = 'TEST-1'").all()
    assert len(rows) == 1 and abs(rows[0][0] - 0.95) < 1e-6 and rows[0][1] == "BLOCK"
    assert rows[0][2][0]["reason"] == "scam-like payment note"


def test_every_analytics_query_runs(engine):
    names = db.list_analytics()
    assert {"fraud_by_hour", "channel_risk", "top_risky_payees", "model_performance",
            "daily_summary", "shared_devices"} <= set(names)
    for name in names:
        rows = db.run_analytics(engine, name)
        assert isinstance(rows, list)
    hours = db.run_analytics(engine, "fraud_by_hour")
    assert len(hours) == 24 and sum(r["confirmed_fraud"] for r in hours) > 0


def test_save_rings_and_case_report(engine):
    ring = {"ring_id": "R001", "pattern": "mule_network", "size": 2, "victims": 3, "suspicious_amount": 5000.0,
            "first_seen": pd.Timestamp("2026-11-29"), "last_seen": pd.Timestamp("2026-11-30"),
            "roles": {"X1": "mule", "C1": "cashout"}}
    db.save_rings(engine, [ring])
    db.save_case_report(engine, "ring", "R001", "template", "# Report", [{"title": "Mule SOP"}])
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM ring_members").scalar() == 2
        assert conn.exec_driver_sql("SELECT count(*) FROM case_reports").scalar() >= 1


def test_pgvector_store_search(engine):
    """Runs where the pgvector extension exists (CI uses the pgvector/pgvector image)."""
    if not db.has_pgvector(engine):
        pytest.skip("pgvector extension not installed on this server")
    from sentinel.copilot.knowledge import KnowledgeBase

    kb = KnowledgeBase(engine, use_pgvector=True)
    assert kb.info["vector_store"] == "pgvector"
    hits = kb.search("victim approved a collect request with a KYC fee note", 2)
    assert hits[0]["doc"] == "02_collect_request_scams"
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM kb_chunks").scalar() == len(kb.chunks)
