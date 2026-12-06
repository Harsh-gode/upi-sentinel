"""Builds and executes notebooks/01_eda.ipynb (so the committed notebook always has fresh outputs).

    python notebooks/build_eda.py
"""

from pathlib import Path

import nbformat as nbf
from nbconvert.preprocessors import ExecutePreprocessor

HERE = Path(__file__).parent
cells = []
md = lambda s: cells.append(nbf.v4.new_markdown_cell(s.strip()))  # noqa: E731
code = lambda s: cells.append(nbf.v4.new_code_cell(s.strip()))  # noqa: E731

md("""
# UPI Sentinel - Exploratory Data Analysis

What does fraud look like in the (synthetic) UPI data, and which signals separate it from genuine payments?
Every modelling choice in the project traces back to a finding here.

**Data**: 30 days of simulated UPI payments - 8,000 customers, 900 merchants, four planted fraud patterns
(account takeover, collect-request scams, mule layering, money cycling) plus deliberately risky-looking genuine
behaviour (shared family phones, travel, group collections).
""")
code("""
import sys; sys.path.insert(0, "..")
import numpy as np, pandas as pd, matplotlib.pyplot as plt, seaborn as sns
from sentinel.data import load_transactions

sns.set_theme(style="whitegrid", palette="deep")
plt.rcParams["figure.figsize"] = (10, 4)
df = load_transactions("../data/transactions.csv")
accounts = pd.read_csv("../data/accounts.csv", parse_dates=["created_at"])
df.head()
""")
md("## 1. Shape, types and data quality")
code("""
print(df.shape)
print(df.dtypes)
print("missing values per column:\\n", df.replace("", np.nan).isna().sum())
print("duplicate txn ids:", df.txn_id.duplicated().sum())
""")
md("""Empty `note` and `merchant_category` values are expected (notes are optional; categories only apply to merchant
payments). No duplicates or invalid amounts.""")
code("""
summary = (df.groupby("fraud_type")
             .agg(payments=("txn_id", "size"), share=("txn_id", lambda s: len(s) / len(df)),
                  total_amount=("amount", "sum"), median_amount=("amount", "median"))
             .sort_values("payments", ascending=False))
summary.style.format({"share": "{:.2%}", "total_amount": "₹{:,.0f}", "median_amount": "₹{:,.0f}"})
""")
md("""## 2. Class imbalance
Fraud is ~1.4% of payments but a much larger share of *value*. Accuracy is useless here (a model that approves
everything is 98.6% accurate), so the project evaluates with **PR-AUC**, precision and recall.""")
code("""
fig, ax = plt.subplots(1, 2, figsize=(11, 3.5))
df.is_fraud.value_counts(normalize=True).rename({0: "genuine", 1: "fraud"}).plot.bar(ax=ax[0], title="Share of payments")
df.groupby("is_fraud").amount.sum().rename({0: "genuine", 1: "fraud"}).div(df.amount.sum()).plot.bar(ax=ax[1], title="Share of value", color="C3")
for a in ax: a.set_xlabel(""); a.tick_params(axis="x", rotation=0)
plt.tight_layout()
""")
md("## 3. Amounts")
code("""
fig, ax = plt.subplots()
for ft, g in df.groupby("fraud_type"):
    sns.kdeplot(np.log10(g.amount), ax=ax, label=ft, fill=ft != "none", alpha=.25, warn_singular=False)
ax.set_xlabel("log10(amount in ₹)"); ax.set_title("Amount distribution by fraud type"); ax.legend()
""")
md("""Account-takeover and cycling payments are much larger than everyday spending, but collect scams sit right in
the genuine range (₹1k-₹10k) - amount alone cannot catch them. This motivated the **amount z-score relative to
each payer's own history** rather than a global amount threshold.""")
md("## 4. When does fraud happen?")
code("""
hourly = df.assign(hour=df.timestamp.dt.hour).groupby("hour").agg(payments=("txn_id", "size"), fraud_rate=("is_fraud", "mean"))
fig, ax1 = plt.subplots()
hourly.payments.plot.bar(ax=ax1, color="lightgray", label="payments")
ax2 = ax1.twinx(); ax2.plot(hourly.index, hourly.fraud_rate * 100, color="C3", marker="o", label="fraud rate %")
ax1.set_ylabel("payments"); ax2.set_ylabel("fraud rate %"); ax1.set_title("Volume vs fraud rate by hour of day")
""")
md("""Genuine traffic peaks in the afternoon; attackers don't follow office hours, so the **fraud rate** is highest at
night. Hour-of-day is encoded as sine/cosine features so 23:00 and 00:00 are close.""")
md("## 5. Channel")
code("""
ch = df.groupby("channel").agg(payments=("txn_id", "size"), fraud_rate=("is_fraud", "mean"))
ch.style.format({"fraud_rate": "{:.2%}"})
""")
code("""
pd.crosstab(df.channel, df.fraud_type, normalize="columns").style.format("{:.0%}").background_gradient(axis=None)
""")
md("""Collect requests carry most of the collect-scam fraud by definition, but genuine collect requests are common
too (bill splits, group collections), so channel is a feature, not a rule.""")
md("## 6. Devices: the strongest single signal")
code("""
dev_accounts = df.groupby("device_id").payer_id.nunique()
df["device_accounts"] = df.device_id.map(dev_accounts)
(df.groupby("fraud_type").device_accounts.describe()[["mean", "50%", "max"]]).round(1)
""")
code("""
fig, ax = plt.subplots()
sns.histplot(data=df[df.device_accounts <= 15], x="device_accounts", hue="is_fraud", stat="probability",
             common_norm=False, discrete=True, ax=ax)
ax.set_title("Accounts per phone: genuine vs fraud")
""")
md("""Most genuine phones belong to one account (median 1; some households share a phone between a few people),
while mule phones are typically shared by ~6 accounts and attacker phones by several victims' accounts. The overlap
in the tail is why this is a feature, not a rule. It becomes `device_n_accounts` - computed *online* (only from
earlier payments) so the model never sees the future.""")
md("## 7. Mules: money in, money out")
code("""
p2p = df[df.payee_type == "user"]
inflow = p2p.groupby("payee_id").agg(received=("amount", "sum"), payers=("payer_id", "nunique"))
outflow = df.groupby("payer_id").amount.sum().rename("sent")
flows = inflow.join(outflow, how="left").fillna(0)
flows["forward_ratio"] = (flows.sent / flows.received).clip(0, 2)
flows["kind"] = flows.index.map(accounts.set_index("account_id").account_type).fillna("user")
flows.groupby("kind")[["payers", "forward_ratio"]].median().round(2)
""")
code("""
fig, ax = plt.subplots()
sns.scatterplot(data=flows.sample(min(4000, len(flows)), random_state=0).query("received > 0"), x="payers",
                y="forward_ratio", hue="kind", alpha=.6, ax=ax)
ax.set_xscale("log"); ax.set_title("Mules receive from many people and forward almost everything")
""")
md("""Mules stand out by receiving from many different people (median 20 payers vs 6 for genuine users) and passing
most of it on (~83%), while cash-out accounts receive and never pay out. Genuine users show high ratios too - the
simulator does not model salary credits, so they spend more than they receive - which is why the real features
look at **timing** (money forwarded within hours of arriving) rather than monthly totals. Group collections are the
main false-positive risk. These become `payee_in_distinct_payers_24h`, `payee_out_in_ratio_24h` and the
pass-through features, and they motivate the **graph-based ring detection**.""")
md("## 8. Payment notes (text)")
code("""
notes = df[df.note.str.strip() != ""].assign(note=lambda d: d.note.str.lower())
print(f"{len(notes)/len(df):.0%} of payments have a note")
top = lambda s: s.str.split().explode().value_counts().head(12)
pd.concat({"genuine": top(notes[notes.is_fraud == 0].note), "collect scams": top(notes[notes.fraud_type == "collect_scam"].note)}, axis=1)
""")
code("""
from sklearn.feature_extraction.text import CountVectorizer
cv = CountVectorizer(ngram_range=(1, 2), min_df=5).fit(notes.note)
X = cv.transform(notes.note)
scam = (notes.fraud_type == "collect_scam").to_numpy()
rate_scam = np.asarray(X[scam].mean(0)).ravel(); rate_gen = np.asarray(X[~scam].mean(0)).ravel()
lift = pd.Series((rate_scam + 1e-4) / (rate_gen + 1e-4), index=cv.get_feature_names_out())
lift.sort_values(ascending=False).head(15).plot.barh(title="Words most over-represented in scam notes (lift)")
plt.gca().invert_yaxis()
""")
md("""Scam pretexts ("fee", "charges", "verification", "urgent") are heavily over-represented - but some genuine
notes overlap ("refund", "advance", "fees"), and ~20% of scams use innocent notes. Hence an **NLP model
(TF-IDF words + character n-grams + logistic regression)** whose output is one feature among many, not a rule.""")
md("## 9. Fraud is growing over time")
code("""
daily = df.set_index("timestamp").resample("D").agg({"is_fraud": "sum", "txn_id": "size"})
ax = daily.is_fraud.plot(title="Fraud payments per day"); ax.set_ylabel("fraud payments")
""")
md("""Fraud volume rises as more mule rings become active. A random train/test split would let the model "see the
future", so the project trains on the first 3 weeks and **tests on the final 9 days**.""")
md("""## Key takeaways → modelling decisions

| Finding | Decision |
|---|---|
| 1.4% fraud, heavy value skew | PR-AUC, precision/recall, two thresholds (REVIEW, BLOCK) |
| Amount only unusual relative to the payer | per-payer running z-score |
| Fraud rate peaks at night | cyclical hour features |
| Phones shared by many accounts | `device_n_accounts` (online) |
| Mules: many payers, forward ~everything | payee/pass-through features + graph ring detection |
| Scam wording in notes | NLP note model as a feature |
| Fraud grows over time | time-based split, no random shuffling |
""")

nb = nbf.v4.new_notebook(cells=cells, metadata={"kernelspec": {"name": "python3", "display_name": "Python 3"}})
ExecutePreprocessor(timeout=600, kernel_name="python3").preprocess(nb, {"metadata": {"path": str(HERE)}})
nbf.write(nb, HERE / "01_eda.ipynb")
print("wrote", HERE / "01_eda.ipynb")
