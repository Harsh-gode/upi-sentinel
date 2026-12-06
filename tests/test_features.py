import pandas as pd

from sentinel.features import FEATURE_NAMES, FeatureStore


def txn(minute, payer="U1", payee="U2", amount=1000.0, device="D1", city="Pune",
        channel="intent", payee_type="user"):
    return {"timestamp": pd.Timestamp("2026-11-01 10:00") + pd.Timedelta(minutes=minute),
            "payer_id": payer, "payee_id": payee, "payee_type": payee_type, "amount": amount,
            "channel": channel, "device_id": device, "city": city}


def test_all_features_present():
    feats = FeatureStore().process(txn(0))
    assert list(feats) == FEATURE_NAMES


def test_no_leakage_current_txn_not_counted():
    store = FeatureStore()
    f = store.compute(txn(0))
    assert f["out_cnt_1h"] == 0 and f["new_payee"] == 1.0
    store.update(txn(0))
    f2 = store.compute(txn(1))
    assert f2["out_cnt_1h"] == 1 and f2["new_payee"] == 0.0


def test_velocity_windows_expire():
    store = FeatureStore()
    for m in range(3):
        store.process(txn(m))
    assert store.compute(txn(5))["out_cnt_10m"] == 3
    assert store.compute(txn(90))["out_cnt_1h"] == 0
    assert store.compute(txn(90))["out_cnt_24h"] == 3


def test_new_device_and_shared_device():
    store = FeatureStore()
    store.process(txn(0, payer="U1", device="D1"))
    store.process(txn(1, payer="U3", device="D9"))
    f = store.compute(txn(2, payer="U1", device="D9"))
    assert f["new_device"] == 1.0
    assert f["device_n_accounts"] == 2.0


def test_mule_passthrough_signal():
    store = FeatureStore()
    store.process(txn(0, payer="V1", payee="MULE", amount=10000))
    f = store.compute(txn(20, payer="MULE", payee="CASH", amount=9500))
    assert f["payer_passthrough_ratio"] > 0.9
    assert f["closest_recent_in_gap"] < 0.1


def test_describe_is_readable():
    import math

    from sentinel.features import describe

    assert describe("log_amount", math.log1p(24000)) == "Rs 24,000"
    assert describe("device_n_accounts", 3) == "3 accounts use this phone"
    assert describe("new_device", 1.0) == "yes"
    assert "hours old" in describe("payee_log_age_h", math.log1p(5))


def test_out_of_order_events_do_not_crash():
    store = FeatureStore()
    store.process(txn(600, payer="U1", payee="U2"))  # later event arrives first
    f = store.process(txn(0, payer="U1", payee="U2"))  # then an earlier one
    assert f["payer_log_age_h"] == 0.0 and f["log_secs_since_last"] >= 0.0
    assert store.compute(txn(5, payer="U1", payee="U9"))["payee_log_age_h"] == 0.0
