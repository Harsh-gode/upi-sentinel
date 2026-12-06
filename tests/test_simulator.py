from sentinel.config import SimConfig
from sentinel.simulator import TXN_COLUMNS, Simulator


def test_simulator_produces_all_fraud_types():
    txns, accounts = Simulator(SimConfig(n_users=600, n_merchants=80, days=10,
                                         n_ato_victims=30, n_collect_scams=30)).run()
    assert list(txns.columns) == TXN_COLUMNS
    assert txns["timestamp"].is_monotonic_increasing
    assert txns["txn_id"].is_unique
    assert (txns["amount"] > 0).all()
    assert {"account_takeover", "collect_scam", "mule_layering", "money_cycling"} <= set(txns["fraud_type"])
    assert 0.005 < txns["is_fraud"].mean() < 0.2
    assert {"user", "merchant", "mule", "cashout", "cycler"} <= set(accounts["account_type"])


def test_simulator_is_reproducible():
    cfg = SimConfig(n_users=300, n_merchants=50, days=5, n_ato_victims=10, n_collect_scams=10)
    a, _ = Simulator(cfg).run()
    b, _ = Simulator(cfg).run()
    assert a.equals(b)
