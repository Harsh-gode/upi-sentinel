"""Synthetic UPI transaction simulator.

Generates realistic everyday UPI activity (merchant QR payments, P2P transfers,
collect requests) for thousands of users, then plants four fraud patterns
seen in Indian digital payments:

1. account_takeover  - attacker gets into a victim's account on a new device
                       and drains it in a quick burst to mule accounts.
2. collect_scam      - victim is tricked into approving a "collect" request
                       from an unknown account (subtle: own device, own city).
3. mule_layering     - mule accounts quickly forward stolen money to other
                       mules and finally to a cash-out account.
4. money_cycling     - a small group of colluding accounts pass the same money
                       around in a loop (A -> B -> C -> A) to fake turnover.

Legitimate behaviour deliberately includes "noise" that looks risky (new
phones, travel, rent payments, night-time spending) so the model has to learn
combinations of signals, not one obvious rule.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import ACCOUNTS_CSV, DATA_DIR, TRANSACTIONS_CSV, SimConfig

CITIES = [
    "Mumbai", "Pune", "Delhi", "Bengaluru", "Hyderabad", "Chennai",
    "Kolkata", "Ahmedabad", "Jaipur", "Lucknow", "Nagpur", "Indore",
]

MERCHANT_CATEGORIES = {
    # category: (amount multiplier, share of merchants)
    "grocery": (0.6, 0.25),
    "food_delivery": (0.8, 0.15),
    "fuel": (1.5, 0.10),
    "pharmacy": (0.9, 0.08),
    "electronics": (6.0, 0.05),
    "clothing": (2.5, 0.10),
    "utilities": (2.0, 0.08),
    "travel": (5.0, 0.06),
    "gaming_wallet": (1.2, 0.05),
    "education": (8.0, 0.03),
    "rent_services": (15.0, 0.05),
}

TXN_COLUMNS = [
    "txn_id", "timestamp", "payer_id", "payee_id", "payee_type", "amount",
    "channel", "device_id", "city", "merchant_category", "note", "is_fraud", "fraud_type",
]

# ---------------------------------------------------------------- payment notes
# UPI lets the payer (or the requester, for collect requests) attach a short
# remark. Scam collect requests often carry tell-tale wording; genuine notes
# overlap with it ("refund", "advance", "fees"), so the NLP model has to learn
# context, not single keywords.
P2P_NOTES = [
    "rent", "dinner", "dinner split", "movie tickets", "chai", "petrol share", "bday gift", "thanks!",
    "trip contribution", "maid salary", "electricity bill share", "groceries", "loan return", "fees",
    "cab", "party", "gift for mom", "office lunch", "refund for extra paid", "as discussed",
    "advance for flat", "wifi bill", "milk", "tuition fees", "repaid", "gym", "cricket kit",
    "pocket money", "medicine", "book money", "sorry for late", "your share", "zomato split",
    "netflix share", "advance salary", "bhai ka paisa", "mummy", "for tickets", "college fees",
]
MERCHANT_NOTES = ["order", "bill", "bill payment", "invoice", "payment", "recharge", "fuel", "groceries"]
GROUP_NOTES = ["goa trip", "society maintenance", "farewell gift", "wedding gift collection",
               "reunion dinner", "festival contribution", "office party fund", "trek booking"]
SCAM_NOTES = [
    "kyc update charges", "refund processing fee", "lottery prize tax", "cashback verification",
    "electricity disconnection fine", "olx advance for item", "army officer advance payment",
    "job registration fee", "courier customs clearance", "credit card reward points redemption",
    "insurance policy bonus release", "part time job task deposit", "amazon refund verify",
    "kbc prize gst", "govt scheme subsidy processing", "sim block reactivation charge",
    "loan approval processing fee", "account unblock verification", "bank kyc pending fine",
    "work from home security deposit", "parcel release charges", "gift card claim fee",
]
SCAM_FLAVOUR = ["", "", " urgent", " pls pay", " sir", " immediately", " today only", " 2nd attempt"]
LAUNDER_NOTES = ["", "", "", "settlement", "payment", "transfer", "ok", "done"]
CYCLE_NOTES = ["invoice", "trade settlement", "goods payment", "stock payment", "consultancy fee"]


@dataclass
class User:
    uid: str
    city: str
    devices: list
    base_amount: float
    rate: float
    peak_hour: float
    created: pd.Timestamp
    peers: list = field(default_factory=list)
    merchants: list = field(default_factory=list)


class Simulator:
    def __init__(self, cfg: SimConfig | None = None):
        self.cfg = cfg = cfg or SimConfig()
        self.rng = np.random.default_rng(cfg.seed)
        # separate stream for notes so adding notes doesn't change any other behaviour
        self.note_rng = np.random.default_rng(cfg.seed + 1000)
        self.start = pd.Timestamp(cfg.start)
        self.end = self.start + pd.Timedelta(days=cfg.days)
        self.rows: list[dict] = []
        self.accounts: list[dict] = []
        self._device_counter = 0

    # ------------------------------------------------------------------ helpers
    def _new_device(self) -> str:
        self._device_counter += 1
        return f"D{self._device_counter:06d}"

    def _day(self, frac: float) -> pd.Timestamp:
        """Point in the simulation at `frac` of the way through (scales with --days)."""
        return self.start + (self.end - self.start) * frac

    def _rand_time(self, lo: pd.Timestamp, hi: pd.Timestamp) -> pd.Timestamp:
        span = max((hi - lo).total_seconds(), 0.0)
        return lo + pd.Timedelta(seconds=float(self.rng.uniform(0, span)))

    def _note(self, fraud_type: str, payee_type: str) -> str:
        r = self.note_rng
        if fraud_type == "collect_scam":
            if r.random() < 0.2:  # some scammers use innocent-looking notes
                return str(r.choice(P2P_NOTES + ["payment", "advance", ""]))
            note = str(r.choice(SCAM_NOTES)) + str(r.choice(SCAM_FLAVOUR))
            return note.upper() if r.random() < 0.15 else note
        if fraud_type == "account_takeover":
            return "" if r.random() < 0.7 else str(r.choice(["transfer", "urgent", "payment", "sent"]))
        if fraud_type == "mule_layering":
            return str(r.choice(LAUNDER_NOTES))
        if fraud_type == "money_cycling":
            return f"{r.choice(CYCLE_NOTES)} {int(r.integers(1000, 9999))}"
        if payee_type == "merchant":
            return "" if r.random() < 0.8 else str(r.choice(MERCHANT_NOTES))
        if r.random() < 0.45:
            return ""
        if r.random() < 0.01:  # genuine notes that sound scammy ("refund processing" between friends)
            return str(r.choice(["refund processing", "kyc docs fee", "registration fee", "advance payment"]))
        return str(r.choice(P2P_NOTES))

    def _add(self, ts, payer, payee, payee_type, amount, channel, device, city,
             category="", is_fraud=0, fraud_type="none", note=None):
        if note is None:
            note = self._note(fraud_type, payee_type)
        self.rows.append({
            "timestamp": ts, "payer_id": payer, "payee_id": payee,
            "payee_type": payee_type, "amount": round(float(max(amount, 1.0)), 2),
            "channel": channel, "device_id": device, "city": city,
            "merchant_category": category, "note": note, "is_fraud": is_fraud,
            "fraud_type": fraud_type,
        })

    # ------------------------------------------------------------------ setup
    def _build_merchants(self):
        cats = list(MERCHANT_CATEGORIES)
        shares = np.array([MERCHANT_CATEGORIES[c][1] for c in cats])
        shares = shares / shares.sum()
        self.merchants = []
        self.merchant_cat = {}
        self.merchant_created = {}
        for i in range(self.cfg.n_merchants):
            mid = f"M{i:04d}"
            cat = str(self.rng.choice(cats, p=shares))
            self.merchants.append(mid)
            self.merchant_cat[mid] = cat
            created = self.start
            if self.rng.random() < 0.15:  # newly onboarded merchants
                created = self._rand_time(self.start, self._day(0.83))
            self.merchant_created[mid] = created
            self.accounts.append({"account_id": mid, "account_type": "merchant",
                                  "ring_id": "", "created_at": created,
                                  "home_city": str(self.rng.choice(CITIES))})

    def _build_users(self):
        rng = self.rng
        self.users: dict[str, User] = {}
        for i in range(self.cfg.n_users):
            uid = f"U{i:05d}"
            # ~10% of genuine users join during the period (new accounts are not all fraud)
            created = self.start
            if rng.random() < 0.10:
                created = self._rand_time(self.start, self._day(0.9))
            n_dev = 1 if rng.random() < 0.8 else 2
            self.users[uid] = User(
                uid=uid,
                city=str(rng.choice(CITIES)),
                devices=[self._new_device() for _ in range(n_dev)],
                base_amount=float(rng.lognormal(np.log(450), 0.6)),
                rate=float(rng.gamma(2.0, self.cfg.avg_txns_per_user_per_day / 2.0)),
                peak_hour=float(rng.normal(15, 3.5)),
                created=created,
            )
            self.accounts.append({"account_id": uid, "account_type": "user",
                                  "ring_id": "", "created_at": created,
                                  "home_city": self.users[uid].city})
        uids = list(self.users)
        # households / small shops: several genuine accounts on one phone
        for _ in range(int(0.07 * len(uids))):
            group = rng.choice(uids, size=int(rng.choice([2, 2, 2, 3, 4])), replace=False)
            shared = self.users[str(group[0])].devices[0]
            for g in group[1:]:
                self.users[str(g)].devices.insert(0, shared)
        for u in self.users.values():
            u.peers = list(rng.choice(uids, size=int(rng.integers(4, 15)), replace=False))
            u.peers = [p for p in u.peers if p != u.uid]
            u.merchants = list(rng.choice(self.merchants, size=int(rng.integers(6, 20)), replace=False))

    # ------------------------------------------------------------------ legit
    def _legit_activity(self):
        rng = self.rng
        uids = list(self.users)
        for u in self.users.values():
            days_active = (self.end - u.created).total_seconds() / 86400
            n = rng.poisson(u.rate * days_active)
            for _ in range(n):
                day_offset = rng.uniform(0, days_active)
                day = (u.created + pd.Timedelta(days=day_offset)).normalize()
                hour = float(rng.normal(u.peak_hour, 4.0) % 24)
                if rng.random() < 0.04:  # legit late-night activity
                    hour = float(rng.uniform(0, 5))
                ts = day + pd.Timedelta(hours=hour)
                if ts < u.created or ts >= self.end:
                    continue

                device = u.devices[0] if rng.random() < 0.85 else str(rng.choice(u.devices))
                if rng.random() < 0.01:  # user gets a new phone
                    device = self._new_device()
                    u.devices.append(device)
                city = u.city if rng.random() < 0.95 else str(rng.choice(CITIES))

                if rng.random() < 0.78:  # merchant payment
                    mid = str(rng.choice(u.merchants)) if rng.random() < 0.9 else str(rng.choice(self.merchants))
                    if ts < self.merchant_created[mid]:
                        continue
                    cat = self.merchant_cat[mid]
                    amt = rng.lognormal(np.log(u.base_amount * MERCHANT_CATEGORIES[cat][0]), 0.7)
                    channel = "qr" if rng.random() < 0.7 else "intent"
                    self._add(ts, u.uid, mid, "merchant", amt, channel, device, city, cat)
                else:  # P2P transfer
                    peer = str(rng.choice(u.peers)) if rng.random() < 0.85 else str(rng.choice(uids))
                    if peer == u.uid:
                        continue
                    amt = rng.lognormal(np.log(u.base_amount * 1.5), 0.9)
                    if rng.random() < 0.02:  # rent / big family transfer
                        amt = rng.uniform(8000, 40000)
                    channel = "collect" if rng.random() < 0.18 else "intent"
                    self._add(ts, u.uid, peer, "user", amt, channel, device, city)

    def _legit_forwarding(self):
        """Genuine users who receive money and pass a similar amount on soon after."""
        rng = self.rng
        uids = list(self.users)
        incoming = [r for r in self.rows if r["payee_type"] == "user" and r["amount"] > 800
                    and r["payee_id"] in self.users and r["is_fraud"] == 0]
        for r in incoming:
            if rng.random() >= 0.08:
                continue
            u = self.users[r["payee_id"]]
            ts = r["timestamp"] + pd.Timedelta(minutes=float(rng.exponential(50) + 2))
            if ts >= self.end:
                continue
            to = str(rng.choice(u.peers)) if rng.random() < 0.7 else str(rng.choice(uids))
            if to == u.uid:
                continue
            self._add(ts, u.uid, to, "user", r["amount"] * rng.uniform(0.7, 1.0), "intent",
                      u.devices[0], u.city)

    def _group_collections(self, n_events: int = 220):
        """Genuine fan-in: one person collects money from many friends (trip, gift,
        society maintenance) and then pays it out - looks a lot like a mule."""
        rng = self.rng
        uids = list(self.users)
        for _ in range(n_events):
            org = self.users[str(rng.choice(uids))]
            t0 = self._rand_time(max(org.created, self.start), self.end - pd.Timedelta(days=1))
            share = rng.uniform(300, 4000)
            group_note = str(self.note_rng.choice(GROUP_NOTES))
            payers = rng.choice(uids, size=int(rng.integers(5, 20)), replace=False)
            total = 0.0
            for p in payers:
                if p == org.uid:
                    continue
                pu = self.users[str(p)]
                ts = t0 + pd.Timedelta(minutes=float(rng.exponential(120)))
                if ts < pu.created or ts >= self.end:
                    continue
                self._add(ts, pu.uid, org.uid, "user", share * rng.uniform(0.95, 1.05),
                          "collect" if rng.random() < 0.4 else "intent", pu.devices[0], pu.city,
                          note=group_note)
                total += share
            ts = t0 + pd.Timedelta(hours=float(rng.uniform(2, 30)))
            if total and ts < self.end:
                mer = str(rng.choice([m for m in self.merchants
                                      if self.merchant_cat[m] in ("travel", "rent_services", "electronics")]))
                self._add(ts, org.uid, mer, "merchant", total * rng.uniform(0.8, 1.0), "intent",
                          org.devices[0], org.city, self.merchant_cat[mer])

    # ------------------------------------------------------------------ fraud
    def _build_mule_rings(self):
        rng = self.rng
        self.rings = []
        self.attacker_devices = [self._new_device() for _ in range(60)]
        for r in range(self.cfg.n_mule_rings):
            rid = f"RING{r:02d}"
            k = int(rng.integers(*self.cfg.mule_ring_size))
            created = self._rand_time(self._day(0.03), self._day(0.8))
            city = str(rng.choice(CITIES))
            shared = [self._new_device() for _ in range(max(1, k // 3))]  # mules share phones
            mules = []
            for j in range(k):
                mid = f"X{r:02d}{j:02d}"
                mules.append(mid)
                self.accounts.append({"account_id": mid, "account_type": "mule",
                                      "ring_id": rid, "created_at": created, "home_city": city})
            cashout = f"C{r:02d}"
            self.accounts.append({"account_id": cashout, "account_type": "cashout",
                                  "ring_id": rid, "created_at": created, "home_city": city})
            # some rings register their mules as small merchants to blend in
            mule_type = "merchant" if r % 3 == 0 else "user"
            ring = {"id": rid, "mules": mules, "cashout": cashout, "created": created,
                    "city": city, "devices": shared, "mule_type": mule_type}
            self.rings.append(ring)
            # camouflage: mules make a few small normal-looking payments (labelled legit)
            for m in mules:
                for _ in range(int(rng.integers(2, 9))):
                    ts = self._rand_time(created, self.end)
                    mer = str(rng.choice(self.merchants))
                    self._add(ts, m, mer, "merchant", rng.uniform(50, 600), "qr",
                              str(rng.choice(shared)), city, self.merchant_cat[mer])

    def _launder(self, ring, mule, amount, ts):
        """Mule forwards stolen money onward in 1-3 chunks, sometimes via another mule."""
        rng = self.rng
        remaining = amount * rng.uniform(0.6, 0.98)
        n_chunks = int(rng.choice([1, 1, 2, 3]))
        others = [m for m in ring["mules"] if m != mule]
        hop_ts = ts
        for c in range(n_chunks):
            chunk = remaining if c == n_chunks - 1 else remaining * rng.uniform(0.3, 0.6)
            remaining -= chunk
            hop_ts = hop_ts + pd.Timedelta(minutes=float(rng.exponential(60) + 2))
            if hop_ts >= self.end:
                return
            dev = str(rng.choice(ring["devices"]))
            if others and rng.random() < 0.5:
                nxt = str(rng.choice(others))
                self._add(hop_ts, mule, nxt, ring["mule_type"], chunk, "intent", dev, ring["city"],
                          is_fraud=1, fraud_type="mule_layering")
                hop2 = hop_ts + pd.Timedelta(minutes=float(rng.exponential(60) + 2))
                if hop2 < self.end:
                    self._add(hop2, nxt, ring["cashout"], "user", chunk * rng.uniform(0.85, 0.99),
                              "intent", dev, ring["city"], is_fraud=1, fraud_type="mule_layering")
            else:
                self._add(hop_ts, mule, ring["cashout"], "user", chunk, "intent", dev, ring["city"],
                          is_fraud=1, fraud_type="mule_layering")

    def _account_takeovers(self):
        rng = self.rng
        victims = rng.choice([u for u in self.users.values() if u.created == self.start],
                             size=self.cfg.n_ato_victims, replace=False)
        for v in victims:
            ring = self.rings[int(rng.integers(len(self.rings)))]
            t0 = self._rand_time(ring["created"] + pd.Timedelta(hours=2), self.end)
            device = str(rng.choice(self.attacker_devices)) if rng.random() < 0.5 else self._new_device()
            city = v.city if rng.random() < 0.3 else str(rng.choice(CITIES))  # 30% spoof same city
            balance = rng.lognormal(np.log(30000), 0.8)
            ts = t0
            for _ in range(int(rng.integers(1, 7))):
                if ts >= self.end:
                    break
                amt = balance * rng.uniform(0.15, 0.45)
                balance -= amt
                mule = str(rng.choice(ring["mules"]))
                self._add(ts, v.uid, mule, ring["mule_type"], amt,
                          "qr" if ring["mule_type"] == "merchant" else "intent", device, city,
                          is_fraud=1, fraud_type="account_takeover")
                self._launder(ring, mule, amt, ts)
                ts = ts + pd.Timedelta(minutes=float(rng.exponential(15) + 1))

    def _collect_scams(self):
        rng = self.rng
        pool = [u for u in self.users.values() if u.created == self.start]
        for _ in range(self.cfg.n_collect_scams):
            v = pool[int(rng.integers(len(pool)))]
            ring = self.rings[int(rng.integers(len(self.rings)))]
            ts = self._rand_time(ring["created"] + pd.Timedelta(hours=1), self.end)
            mule = str(rng.choice(ring["mules"]))
            amt = rng.lognormal(np.log(3500), 0.9)
            channel = "collect" if ring["mule_type"] == "user" else str(rng.choice(["qr", "intent"]))
            # victim's own phone, own city, normal hours -> subtle
            self._add(ts, v.uid, mule, ring["mule_type"], amt, channel, v.devices[0], v.city,
                      is_fraud=1, fraud_type="collect_scam")
            self._launder(ring, mule, amt, ts)
            if rng.random() < 0.25:  # scammer convinces victim to "retry"
                ts2 = ts + pd.Timedelta(minutes=float(rng.uniform(2, 15)))
                if ts2 < self.end:
                    self._add(ts2, v.uid, mule, ring["mule_type"], amt, channel, v.devices[0], v.city,
                              is_fraud=1, fraud_type="collect_scam")
                    self._launder(ring, mule, amt, ts2)

    def _money_cycling(self):
        rng = self.rng
        for g in range(self.cfg.n_cycling_groups):
            k = int(rng.integers(3, 5))
            rid = f"CYC{g:02d}"
            created = self._rand_time(self.start, self._day(0.66))
            city = str(rng.choice(CITIES))
            members = []
            for j in range(k):
                aid = f"Y{g:02d}{j:02d}"
                members.append(aid)
                self.accounts.append({"account_id": aid, "account_type": "cycler",
                                      "ring_id": rid, "created_at": created, "home_city": city})
            devices = {m: self._new_device() for m in members}
            for _ in range(int(rng.integers(2, 6))):  # rounds
                ts = self._rand_time(created, self.end - pd.Timedelta(hours=6))
                amt = rng.uniform(20000, 90000)
                for i, m in enumerate(members):
                    nxt = members[(i + 1) % k]
                    ts = ts + pd.Timedelta(minutes=float(rng.uniform(10, 120)))
                    amt = amt * rng.uniform(0.97, 1.0)
                    self._add(ts, m, nxt, "user", amt, "intent", devices[m], city,
                              is_fraud=1, fraud_type="money_cycling")

    # ------------------------------------------------------------------ run
    def run(self) -> tuple[pd.DataFrame, pd.DataFrame]:
        self._build_merchants()
        self._build_users()
        self._build_mule_rings()
        self._legit_activity()
        self._legit_forwarding()
        self._group_collections()
        self._account_takeovers()
        self._collect_scams()
        self._money_cycling()

        df = pd.DataFrame(self.rows)
        df["timestamp"] = pd.to_datetime(df["timestamp"]).dt.floor("s")
        df = df[df["timestamp"] < self.end].sort_values("timestamp", kind="stable").reset_index(drop=True)
        df.insert(0, "txn_id", [f"T{i:07d}" for i in range(len(df))])
        accounts = pd.DataFrame(self.accounts)
        return df[TXN_COLUMNS], accounts


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic UPI transactions")
    parser.add_argument("--users", type=int, default=SimConfig.n_users)
    parser.add_argument("--days", type=int, default=SimConfig.days)
    parser.add_argument("--seed", type=int, default=SimConfig.seed)
    args = parser.parse_args()

    cfg = SimConfig(n_users=args.users, days=args.days, seed=args.seed)
    txns, accounts = Simulator(cfg).run()
    DATA_DIR.mkdir(exist_ok=True)
    txns.to_csv(TRANSACTIONS_CSV, index=False)
    accounts.to_csv(ACCOUNTS_CSV, index=False)
    print(f"Wrote {len(txns):,} transactions ({txns.is_fraud.mean():.2%} fraud) -> {TRANSACTIONS_CSV}")
    print(txns.fraud_type.value_counts().to_string())


if __name__ == "__main__":
    main()
