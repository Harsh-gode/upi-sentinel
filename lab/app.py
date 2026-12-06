"""UPI Sentinel Model Lab - an internal Streamlit tool for the data-science team.

    streamlit run lab/app.py

Tabs
* Threshold simulator: move the REVIEW/BLOCK thresholds and see the trade-off
  between fraud caught, false alarms and analyst workload.
* Model evaluation: precision-recall and ROC curves, confusion matrix,
  XGBoost vs logistic-regression baseline, recall by fraud type.
* NLP note model: score any payment note and see the words the model learned.
* Workload forecast: regression forecast of hourly payments and fraud.
"""

import json
import sys
from pathlib import Path

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st
from sklearn.metrics import confusion_matrix, precision_recall_curve, roc_curve

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from sentinel.config import METRICS_PATH, MODEL_META_PATH, NOTE_MODEL_PATH, TEST_PREDICTIONS_PATH  # noqa: E402
from sentinel.forecast import FORECAST_PATH  # noqa: E402

st.set_page_config(page_title="UPI Sentinel · Model Lab", page_icon="🛡️", layout="wide")


@st.cache_data
def load():
    preds = pd.read_csv(TEST_PREDICTIONS_PATH, parse_dates=["timestamp"])
    meta = json.loads(MODEL_META_PATH.read_text())
    metrics = json.loads(METRICS_PATH.read_text())
    forecast = pd.read_csv(FORECAST_PATH, parse_dates=["hour"]) if FORECAST_PATH.exists() else None
    return preds, meta, metrics, forecast


@st.cache_resource
def note_model():
    from sentinel.nlp import NoteClassifier

    return NoteClassifier.load(NOTE_MODEL_PATH)


def inr(x: float) -> str:
    return f"₹{x:,.0f}"


if not TEST_PREDICTIONS_PATH.exists():
    st.error("No trained model found. Run `make pipeline` first.")
    st.stop()

preds, meta, metrics, forecast = load()
y, p = preds["is_fraud"].to_numpy(), preds["p_xgb"].to_numpy()
days = (preds["timestamp"].max() - preds["timestamp"].min()).total_seconds() / 86400

st.title("🛡️ UPI Sentinel · Model Lab")
st.caption(f"Held-out test period: {len(preds):,} payments over {days:.1f} days · "
           f"{y.mean():.2%} fraud · synthetic data")

tab1, tab2, tab3, tab4 = st.tabs(["Threshold simulator", "Model evaluation", "NLP note model", "Workload forecast"])

# ------------------------------------------------------------------ thresholds
with tab1:
    st.subheader("What happens if we change the thresholds?")
    grid = np.unique(np.concatenate([np.logspace(-4, -0.01, 120), [meta["review_threshold"], meta["block_threshold"]]]))
    c1, c2, c3 = st.columns(3)
    review = c1.select_slider("REVIEW threshold", options=grid, value=meta["review_threshold"],
                              format_func=lambda v: f"{v:.4f}")
    block = c2.select_slider("BLOCK threshold", options=grid, value=meta["block_threshold"],
                             format_func=lambda v: f"{v:.4f}")
    minutes = c3.number_input("Analyst minutes per REVIEW", 1, 60, 4)
    if block < review:
        st.warning("BLOCK threshold is below REVIEW - every flagged payment would be blocked.")

    flagged, blocked = p >= review, p >= block
    tp = (flagged & (y == 1)).sum()
    reviews = (flagged & ~blocked).sum()
    genuine_blocked = (blocked & (y == 0)).sum()
    fraud_value = preds.loc[y == 1, "amount"].sum()
    caught_value = preds.loc[flagged & (y == 1), "amount"].sum()

    k = st.columns(5)
    k[0].metric("Fraud caught", f"{tp / max(y.sum(), 1):.1%}", f"{tp:,} of {int(y.sum()):,}")
    k[1].metric("Alert precision", f"{tp / max(flagged.sum(), 1):.1%}")
    k[2].metric("Genuine payments blocked / day", f"{genuine_blocked / days:,.1f}")
    k[3].metric("Analyst hours / day", f"{reviews * minutes / 60 / days:,.1f}", f"{reviews / days:,.0f} reviews/day")
    k[4].metric("Fraud value caught", f"{caught_value / fraud_value:.1%}", inr(caught_value))

    missed = preds[(y == 1) & ~flagged]
    st.markdown("**Missed fraud by type**")
    st.dataframe(missed.groupby("fraud_type").agg(missed=("txn_id", "size"), amount=("amount", "sum"))
                 .reset_index().style.format({"amount": "₹{:,.0f}"}), hide_index=True, use_container_width=True)

    curve = pd.DataFrame({"threshold": grid})
    curve["recall"] = [((p >= t) & (y == 1)).sum() / y.sum() for t in grid]
    curve["precision"] = [((p >= t) & (y == 1)).sum() / max((p >= t).sum(), 1) for t in grid]
    long = curve.melt("threshold", var_name="metric")
    chart = alt.Chart(long).mark_line().encode(
        x=alt.X("threshold:Q", scale=alt.Scale(type="log")), y="value:Q", color="metric:N")
    rule = alt.Chart(pd.DataFrame({"t": [review, block], "which": ["review", "block"]})).mark_rule(
        strokeDash=[4, 4]).encode(x="t:Q", color=alt.value("#888"))
    st.altair_chart(chart + rule, use_container_width=True)

# ------------------------------------------------------------------ evaluation
with tab2:
    st.subheader("XGBoost vs logistic-regression baseline (test period)")
    rows = []
    for name, col in (("XGBoost", "p_xgb"), ("Logistic regression", "p_logreg")):
        prec, rec, _ = precision_recall_curve(y, preds[col])
        rows.append(pd.DataFrame({"recall": rec, "precision": prec, "model": name}).iloc[::25])
    pr = pd.concat(rows)
    rocs = []
    for name, col in (("XGBoost", "p_xgb"), ("Logistic regression", "p_logreg")):
        fpr, tpr, _ = roc_curve(y, preds[col])
        rocs.append(pd.DataFrame({"false_positive_rate": fpr, "true_positive_rate": tpr, "model": name}).iloc[::10])
    c1, c2 = st.columns(2)
    c1.altair_chart(alt.Chart(pr).mark_line().encode(x="recall:Q", y=alt.Y("precision:Q", scale=alt.Scale(
        domain=[0, 1])), color="model:N").properties(title="Precision-recall curve"), use_container_width=True)
    c2.altair_chart(alt.Chart(pd.concat(rocs)).mark_line().encode(
        x=alt.X("false_positive_rate:Q", scale=alt.Scale(type="symlog", constant=0.001)), y="true_positive_rate:Q",
        color="model:N").properties(title="ROC curve (log x-axis)"), use_container_width=True)

    table = pd.DataFrame({
        m: {k: v for k, v in metrics[key].items() if isinstance(v, (int, float))}
        for m, key in (("XGBoost", "xgboost"), ("Logistic regression", "baseline_logreg"))
    })
    c1, c2 = st.columns([1.3, 1])
    c1.markdown("**Metrics at tuned thresholds**")
    c1.dataframe(table, use_container_width=True)
    cm = confusion_matrix(y, p >= meta["review_threshold"])
    c2.markdown("**Confusion matrix at REVIEW threshold**")
    c2.dataframe(pd.DataFrame(cm, index=["actual genuine", "actual fraud"], columns=["allowed", "flagged"]),
                 use_container_width=True)
    c2.markdown("**Recall by fraud type**")
    c2.dataframe(pd.DataFrame({"XGBoost": metrics["xgboost"]["recall_by_fraud_type"],
                               "LogReg": metrics["baseline_logreg"]["recall_by_fraud_type"]}),
                 use_container_width=True)
    st.markdown("**Top features (XGBoost gain)**")
    st.bar_chart(pd.Series(metrics["top_features"]).sort_values())

# ------------------------------------------------------------------ NLP
with tab3:
    st.subheader("Scam-wording classifier for payment notes")
    nlp = metrics.get("nlp_note_model", {})
    c = st.columns(3)
    c[0].metric("PR-AUC (test notes)", nlp.get("pr_auc"))
    c[1].metric("Notes scored", f"{nlp.get('notes_scored', 0):,}")
    c[2].metric("Fraud notes in test", nlp.get("fraud_notes"))
    note = st.text_input("Try a payment note", "refund processing fee urgent")
    if note:
        score = note_model()(note)
        st.progress(min(score, 1.0), text=f"Scam-likeness: {score:.1%}")
    examples = ["dinner split", "rent", "kyc update charges", "lottery prize tax", "bhai ka paisa",
                "job registration fee", "goa trip", "electricity bill share", "sim block reactivation charge"]
    st.dataframe(pd.DataFrame({"note": examples, "scam_likeness": [note_model()(e) for e in examples]})
                 .sort_values("scam_likeness", ascending=False).style.format({"scam_likeness": "{:.1%}"}),
                 hide_index=True, use_container_width=True)
    st.markdown("**Words and phrases most associated with scams**")
    st.dataframe(pd.DataFrame(nlp.get("top_scam_terms", []), columns=["term", "weight"]), hide_index=True)

# ------------------------------------------------------------------ forecast
with tab4:
    st.subheader("Regression forecast of hourly workload")
    fc = metrics.get("workload_forecast")
    if forecast is None or not fc:
        st.info("Run `python -m sentinel.forecast` to build the forecast.")
    else:
        target = st.radio("Series", ["payments", "fraud"], horizontal=True)
        m = pd.DataFrame(fc[target]).T
        st.dataframe(m, use_container_width=True)
        long = forecast.melt("hour", [f"{target}_actual", f"{target}_ridge"], var_name="series")
        st.altair_chart(alt.Chart(long).mark_line().encode(x="hour:T", y="value:Q", color="series:N"),
                        use_container_width=True)
        if target == "fraud":
            st.caption("Fraud arrives in bursts driven by attackers, not the calendar - so hourly fraud volume is "
                       "hard to forecast (negative R²). Payment volume, which drives analyst workload, is very "
                       "predictable.")
