import pandas as pd

from sentinel.graph import detect_rings


def _df(rows):
    base = pd.Timestamp("2026-11-01 10:00")
    return pd.DataFrame([
        {"timestamp": base + pd.Timedelta(minutes=i), "payer_id": a, "payee_id": b,
         "payee_type": "user", "amount": amt, "device_id": dev}
        for i, (a, b, amt, dev) in enumerate(rows)
    ])


def test_detects_mule_ring_with_victims():
    rows = [
        ("V1", "M1", 10000, "DV1"), ("V2", "M1", 8000, "DV2"), ("V3", "M2", 5000, "DV3"),
        ("M1", "M2", 9000, "DM"), ("M2", "CASH", 13000, "DM"),
        ("U1", "SHOP", 200, "DU1"),  # normal payment
    ]
    df = _df(rows)
    scores = [0.9] * 5 + [0.01]
    result = detect_rings(df, scores, threshold=0.5)
    assert len(result["rings"]) == 1
    ring = result["rings"][0]
    assert set(ring["members"]) == {"M1", "M2", "CASH"}
    assert ring["victims"] == 3
    assert result["roles"]["V1"] == "victim" and result["roles"]["CASH"] == "cashout"


def test_detects_money_cycle():
    rows = [("A", "B", 50000, "D1"), ("B", "C", 49000, "D2"), ("C", "A", 48000, "D3")]
    result = detect_rings(_df(rows), [0.9, 0.9, 0.9], threshold=0.5)
    ring = result["rings"][0]
    assert ring["pattern"] == "money_cycling"
    assert sorted(ring["cycles"][0]) == ["A", "B", "C"]


def test_low_scores_produce_no_rings():
    rows = [("A", "B", 500, "D1"), ("B", "C", 400, "D2"), ("C", "A", 300, "D3")]
    assert detect_rings(_df(rows), [0.01] * 3, threshold=0.5)["rings"] == []
