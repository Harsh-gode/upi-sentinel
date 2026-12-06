"""Online feature store.

Features are computed one transaction at a time, using only what was known
*before* that transaction happened. The exact same class is used for:

* offline training (replaying history in time order), and
* online serving (the FastAPI service updates it on every request).

Sharing one implementation avoids training/serving skew, a common reason real
fraud models perform worse in production than in the notebook.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

H = 3600.0

FEATURE_NAMES = [
    "log_amount", "amount_z", "payer_log_txn_count", "payer_log_age_h",
    "hour_sin", "hour_cos", "is_night", "log_secs_since_last",
    "out_cnt_10m", "out_cnt_1h", "out_log_amt_1h", "out_cnt_24h",
    "new_device", "device_n_accounts", "new_city", "new_payee",
    "payee_is_merchant", "channel_collect", "channel_qr",
    "payee_log_age_h", "payee_in_distinct_payers_24h", "payee_in_cnt_1h",
    "payee_in_log_amt_24h", "payee_out_in_ratio_24h",
    "payer_in_log_amt_6h", "payer_passthrough_ratio", "closest_recent_in_gap",
    "has_note", "note_risk",
]

# Plain-English descriptions used when explaining a decision to an analyst
FEATURE_LABELS = {
    "log_amount": "transaction amount",
    "amount_z": "amount unusual for this payer",
    "payer_log_txn_count": "payer's transaction history length",
    "payer_log_age_h": "payer account age",
    "hour_sin": "time of day",
    "hour_cos": "time of day",
    "is_night": "night-time transaction",
    "log_secs_since_last": "time since payer's previous transaction",
    "out_cnt_10m": "payments sent in last 10 minutes",
    "out_cnt_1h": "payments sent in last hour",
    "out_log_amt_1h": "amount sent in last hour",
    "out_cnt_24h": "payments sent in last 24 hours",
    "new_device": "new device for this payer",
    "device_n_accounts": "device shared by several accounts",
    "new_city": "new location for this payer",
    "new_payee": "first payment to this payee",
    "payee_is_merchant": "payee is a merchant",
    "channel_collect": "collect request",
    "channel_qr": "QR payment",
    "payee_log_age_h": "payee account age",
    "payee_in_distinct_payers_24h": "payee receiving from many people",
    "payee_in_cnt_1h": "payee's incoming payments in last hour",
    "payee_in_log_amt_24h": "payee's incoming amount in last 24 hours",
    "payee_out_in_ratio_24h": "payee quickly forwards what it receives",
    "payer_in_log_amt_6h": "payer received money recently",
    "payer_passthrough_ratio": "payer forwarding money it just received",
    "closest_recent_in_gap": "amount matches money just received",
    "has_note": "payment note present",
    "note_risk": "scam-like payment note",
}


@dataclass
class AccountState:
    first_seen: float
    n_out: int = 0
    mean_log_amt: float = 0.0
    m2_log_amt: float = 0.0
    last_out_ts: float | None = None
    devices: set = field(default_factory=set)
    cities: set = field(default_factory=set)
    payees: set = field(default_factory=set)
    out_events: deque = field(default_factory=deque)  # (ts, amount)
    in_events: deque = field(default_factory=deque)   # (ts, amount, payer)


def _prune(events: deque, now: float, window: float):
    while events and now - events[0][0] > window:
        events.popleft()


class FeatureStore:
    def __init__(self, note_model=None):
        """note_model: callable note -> scam probability (see nlp.NoteClassifier)."""
        self.accounts: dict[str, AccountState] = {}
        self.device_accounts: dict[str, set] = {}
        self.note_model = note_model

    def _get(self, aid: str, ts: float) -> AccountState:
        st = self.accounts.get(aid)
        if st is None:
            st = AccountState(first_seen=ts)
            self.accounts[aid] = st
        return st

    # ---------------------------------------------------------------- compute
    def compute(self, txn: dict) -> dict:
        """Features for `txn` using only state from earlier transactions."""
        ts = pd.Timestamp(txn["timestamp"]).timestamp()
        amount = float(txn["amount"])
        log_amt = math.log1p(amount)
        payer = self._get(txn["payer_id"], ts)
        payee = self._get(txn["payee_id"], ts)
        for st in (payer, payee):
            _prune(st.out_events, ts, 24 * H)
            _prune(st.in_events, ts, 24 * H)

        hour = pd.Timestamp(txn["timestamp"]).hour + pd.Timestamp(txn["timestamp"]).minute / 60
        has_hist = payer.n_out > 0

        if payer.n_out >= 3:
            std = math.sqrt(payer.m2_log_amt / (payer.n_out - 1)) or 0.5
            amount_z = (log_amt - payer.mean_log_amt) / max(std, 0.3)
        else:
            amount_z = 0.0

        out = payer.out_events
        out_1h = [a for t, a in out if ts - t <= H]
        payer_in_6h = [(t, a) for t, a, _ in payer.in_events if ts - t <= 6 * H]
        in_amt_6h = sum(a for _, a in payer_in_6h)
        closest_gap = min((abs(amount - a) / a for _, a in payer_in_6h), default=1.0)

        p_in = payee.in_events
        p_in_amt_24h = sum(a for _, a, _ in p_in)
        p_out_amt_24h = sum(a for _, a in payee.out_events)

        note = str(txn.get("note") or "").strip()
        device = txn["device_id"]
        dev_accounts = self.device_accounts.get(device, set())
        n_dev_acc = len(dev_accounts | {txn["payer_id"]})

        return {
            "log_amount": log_amt,
            "amount_z": float(np.clip(amount_z, -6, 6)),
            "payer_log_txn_count": math.log1p(payer.n_out),
            "payer_log_age_h": math.log1p(max(ts - payer.first_seen, 0.0) / H),
            "hour_sin": math.sin(2 * math.pi * hour / 24),
            "hour_cos": math.cos(2 * math.pi * hour / 24),
            "is_night": float(hour < 5),
            "log_secs_since_last": math.log1p(max(ts - payer.last_out_ts, 0.0)) if payer.last_out_ts else -1.0,
            "out_cnt_10m": float(sum(1 for t, _ in out if ts - t <= 600)),
            "out_cnt_1h": float(len(out_1h)),
            "out_log_amt_1h": math.log1p(sum(out_1h)),
            "out_cnt_24h": float(len(out)),
            "new_device": float(has_hist and device not in payer.devices),
            "device_n_accounts": float(n_dev_acc),
            "new_city": float(has_hist and txn["city"] not in payer.cities),
            "new_payee": float(txn["payee_id"] not in payer.payees),
            "payee_is_merchant": float(txn["payee_type"] == "merchant"),
            "channel_collect": float(txn["channel"] == "collect"),
            "channel_qr": float(txn["channel"] == "qr"),
            "payee_log_age_h": math.log1p(max(ts - payee.first_seen, 0.0) / H),
            "payee_in_distinct_payers_24h": float(len({p for _, _, p in p_in})),
            "payee_in_cnt_1h": float(sum(1 for t, _, _ in p_in if ts - t <= H)),
            "payee_in_log_amt_24h": math.log1p(p_in_amt_24h),
            "payee_out_in_ratio_24h": float(min(p_out_amt_24h / p_in_amt_24h, 3.0)) if p_in_amt_24h else 0.0,
            "payer_in_log_amt_6h": math.log1p(in_amt_6h),
            "payer_passthrough_ratio": float(min(amount / in_amt_6h, 3.0)) if in_amt_6h else 0.0,
            "closest_recent_in_gap": float(min(closest_gap, 1.0)),
            "has_note": float(bool(note)),
            "note_risk": float(self.note_model(note)) if (note and self.note_model) else 0.0,
        }

    # ---------------------------------------------------------------- update
    def update(self, txn: dict):
        """Record `txn` so later transactions can see it."""
        ts = pd.Timestamp(txn["timestamp"]).timestamp()
        amount = float(txn["amount"])
        log_amt = math.log1p(amount)
        payer = self._get(txn["payer_id"], ts)
        payee = self._get(txn["payee_id"], ts)
        # late-arriving (out-of-order) events: keep the earliest time we have seen
        payer.first_seen = min(payer.first_seen, ts)
        payee.first_seen = min(payee.first_seen, ts)

        payer.n_out += 1
        delta = log_amt - payer.mean_log_amt
        payer.mean_log_amt += delta / payer.n_out
        payer.m2_log_amt += delta * (log_amt - payer.mean_log_amt)
        payer.last_out_ts = max(payer.last_out_ts or ts, ts)
        payer.devices.add(txn["device_id"])
        payer.cities.add(txn["city"])
        payer.payees.add(txn["payee_id"])
        payer.out_events.append((ts, amount))
        payee.in_events.append((ts, amount, txn["payer_id"]))
        self.device_accounts.setdefault(txn["device_id"], set()).add(txn["payer_id"])

    def process(self, txn: dict) -> dict:
        feats = self.compute(txn)
        self.update(txn)
        return feats


def build_feature_matrix(df: pd.DataFrame, store: FeatureStore | None = None) -> tuple[pd.DataFrame, FeatureStore]:
    """Replay transactions in time order and return one feature row per transaction."""
    store = store or FeatureStore()
    rows = [store.process(t) for t in df.to_dict("records")]
    return pd.DataFrame(rows, columns=FEATURE_NAMES, index=df.index), store


def _money(v: float) -> str:
    return f"Rs {math.expm1(v):,.0f}"


def _age(v: float) -> str:
    hours = math.expm1(v)
    return f"{hours:.0f} hours old" if hours < 48 else f"{hours / 24:.0f} days old"


def describe(name: str, v: float) -> str:
    """Human-readable value of a feature, shown next to the reason in explanations."""
    yes_no = "yes" if v >= 0.5 else "no"
    if name in ("log_amount", "out_log_amt_1h", "payee_in_log_amt_24h", "payer_in_log_amt_6h"):
        return _money(v)
    if name in ("payer_log_age_h", "payee_log_age_h"):
        return _age(v)
    if name == "amount_z":
        return f"{v:+.1f} std. dev. from this payer's usual amount"
    if name == "payer_log_txn_count":
        return f"{math.expm1(v):.0f} earlier payments"
    if name in ("hour_sin", "hour_cos"):
        return "unusual hour"
    if name == "is_night":
        return "between midnight and 5 am" if v >= 0.5 else "daytime"
    if name == "log_secs_since_last":
        return "first payment seen" if v < 0 else f"{math.expm1(v) / 60:,.0f} min since last payment"
    if name.startswith("out_cnt") or name == "payee_in_cnt_1h":
        return f"{v:.0f} payments"
    if name == "device_n_accounts":
        return f"{v:.0f} accounts use this phone"
    if name == "payee_in_distinct_payers_24h":
        return f"{v:.0f} different payers in 24 h"
    if name == "payee_out_in_ratio_24h":
        return f"sends on {v:.0%} of what it receives"
    if name == "payer_passthrough_ratio":
        return f"{v:.0%} of money received in last 6 h"
    if name == "closest_recent_in_gap":
        return f"within {v:.0%} of a recent incoming amount"
    if name == "note_risk":
        return f"{v:.0%} scam-likeness"
    return yes_no
