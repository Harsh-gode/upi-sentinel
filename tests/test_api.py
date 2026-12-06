import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(trained_model):
    os.environ["SENTINEL_WARMUP_DAYS"] = "3"  # keep tests fast
    from sentinel.api import app
    with TestClient(app) as c:
        yield c


def payload(**kw):
    base = {"timestamp": "2026-11-30T14:00:00", "payer_id": "U00001", "payee_id": "M0001",
            "payee_type": "merchant", "amount": 250.0, "channel": "qr",
            "device_id": "D000001", "city": "Mumbai", "merchant_category": "grocery"}
    return {**base, **kw}


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok" and body["model_loaded"]


def test_score_returns_decision(client):
    r = client.post("/transactions/score", json=payload())
    assert r.status_code == 200
    body = r.json()
    assert 0.0 <= body["fraud_probability"] <= 1.0
    assert body["decision"] in {"ALLOW", "REVIEW", "BLOCK"}


def test_suspicious_burst_gets_flagged_with_reasons(client):
    decisions = []
    for i in range(5):
        r = client.post("/transactions/score", json=payload(
            timestamp=f"2026-11-30T23:{10 + i * 2}:00", payer_id="U00002", payee_id=f"XNEW{i}",
            payee_type="user", amount=18000 - i * 2000, channel="intent",
            device_id="D_ATTACKER", city="Kolkata", merchant_category=""))
        decisions.append(r.json())
    assert any(d["decision"] != "ALLOW" for d in decisions)
    flagged = next(d for d in decisions if d["decision"] != "ALLOW")
    assert flagged["reasons"] and flagged["reasons"][0]["impact"] > 0


def test_validation_rejects_bad_amount(client):
    assert client.post("/transactions/score", json=payload(amount=-5)).status_code == 422


def test_stats_alerts_rings(client):
    assert client.get("/stats").json()["scored"] >= 1
    assert isinstance(client.get("/alerts").json(), list)
    assert "rings" in client.get("/rings").json()


def test_unknown_account_404(client):
    assert client.get("/accounts/NOPE").status_code == 404


def test_alerts_carry_reasons(client):
    flagged = client.get("/alerts").json()
    assert flagged, "earlier tests should have produced at least one alert"
    assert flagged[0]["reasons"] and "score" in flagged[0]


def test_demo_stream_timeline_and_rings(client):
    import time

    status = client.post("/demo/start", json={"rate": 2000, "limit": 1000}).json()
    assert status["total"] > 0
    for _ in range(300):
        if not client.get("/demo/status").json()["running"]:
            break
        time.sleep(0.1)
    status = client.get("/demo/status").json()
    assert status["sent"] >= 1000 and status["errors"] == 0, status
    timeline = client.get("/timeline", params={"bucket_minutes": 60}).json()
    assert timeline and {"time", "ALLOW", "REVIEW", "BLOCK"} <= set(timeline[0])
    rings = client.get("/rings").json()
    if rings["count"]:
        ring = client.get(f"/rings/{rings['rings'][0]['ring_id']}").json()
        assert ring["graph"]["nodes"] and ring["graph"]["links"]
    assert client.post("/demo/stop").json()["running"] is False


def test_unknown_ring_404(client):
    assert client.get("/rings/R999").status_code == 404
