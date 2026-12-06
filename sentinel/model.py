"""Train, evaluate and explain the transaction-level fraud model.

* Time-based split (train on earlier days, test on later days) - a random split
  would leak future behaviour into training and overstate accuracy.
* Logistic regression baseline vs XGBoost, compared on PR-AUC (the right
  metric when fraud is ~2-3% of traffic; accuracy would be misleading).
* Two decision thresholds tuned on a validation window:
    REVIEW - send to an analyst queue
    BLOCK  - stop the payment outright (requires very high precision)
* Per-decision explanations from XGBoost's built-in SHAP contributions.
"""

from __future__ import annotations

import json
import time

import numpy as np
import pandas as pd
import xgboost as xgb
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    precision_recall_curve,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .config import (
    ARTIFACT_DIR,
    METRICS_PATH,
    MODEL_META_PATH,
    MODEL_PATH,
    NOTE_MODEL_PATH,
    TEST_PREDICTIONS_PATH,
    TRAIN_DAYS,
)
from .data import load_transactions
from .features import FEATURE_LABELS, FEATURE_NAMES, FeatureStore, build_feature_matrix, describe
from .nlp import NoteClassifier
from .nlp import evaluate as evaluate_notes

XGB_PARAMS = dict(
    n_estimators=400, max_depth=5, learning_rate=0.05, subsample=0.9,
    colsample_bytree=0.8, min_child_weight=3, eval_metric="aucpr",
    tree_method="hist", random_state=42,
)


def time_split(df: pd.DataFrame, train_days: int = TRAIN_DAYS, val_days: int = 4):
    start = df["timestamp"].min().normalize()
    train_end = start + pd.Timedelta(days=train_days)
    fit_end = train_end - pd.Timedelta(days=val_days)
    fit = df["timestamp"] < fit_end
    val = (df["timestamp"] >= fit_end) & (df["timestamp"] < train_end)
    test = df["timestamp"] >= train_end
    return fit, val, test


def threshold_for_precision(y, p, target: float) -> float:
    """Lowest threshold whose precision on (y, p) is at least `target`."""
    prec, _, thr = precision_recall_curve(y, p)
    ok = np.where(prec[:-1] >= target)[0]
    return float(thr[ok[0]]) if len(ok) else 0.99


def evaluate(y, p, review_thr, block_thr, fraud_type=None, amounts=None) -> dict:
    out = {
        "pr_auc": round(float(average_precision_score(y, p)), 4),
        "roc_auc": round(float(roc_auc_score(y, p)), 4),
    }
    for name, thr in (("review", review_thr), ("block", block_thr)):
        pred = (p >= thr).astype(int)
        out[f"{name}_threshold"] = round(thr, 4)
        out[f"{name}_precision"] = round(float(precision_score(y, pred, zero_division=0)), 4)
        out[f"{name}_recall"] = round(float(recall_score(y, pred)), 4)
        out[f"{name}_alerts_per_1k_txns"] = round(1000 * float(pred.mean()), 2)
    if fraud_type is not None:
        flagged = p >= review_thr
        out["recall_by_fraud_type"] = {
            ft: round(float(flagged[(fraud_type == ft).to_numpy()].mean()), 4)
            for ft in sorted(fraud_type.unique()) if ft != "none"
        }
    if amounts is not None:
        fraud_amt = amounts[y == 1].sum()
        caught = amounts[(y == 1) & (p >= review_thr)].sum()
        out["fraud_value_caught_pct"] = round(float(caught / fraud_amt), 4)
    return out


def train(df: pd.DataFrame | None = None, verbose: bool = True) -> dict:
    df = df if df is not None else load_transactions()
    if "note" not in df:
        df = df.assign(note="")
    y = df["is_fraud"].to_numpy()
    fit, val, test = time_split(df)

    # --- NLP note model: trained on the fit window only, then used as a feature.
    # It learns from customer-initiated payments (genuine vs reported scams/takeovers);
    # mule-to-mule transfers are the graph and velocity features' job.
    customer = df["fraud_type"].isin(["none", "collect_scam", "account_takeover"]) & (df["note"].str.strip() != "")
    note_model = NoteClassifier().fit(df.loc[fit & customer, "note"], y[(fit & customer).to_numpy()])
    nlp_metrics = evaluate_notes(note_model, df.loc[test & customer, "note"].to_numpy(),
                                 y[(test & customer).to_numpy()])
    nlp_metrics["top_scam_terms"] = note_model.top_terms(12)

    X, _ = build_feature_matrix(df, FeatureStore(note_model=note_model))

    # --- baseline
    baseline = make_pipeline(StandardScaler(), LogisticRegression(max_iter=2000, class_weight="balanced"))
    baseline.fit(X[fit], y[fit])
    p_base_val = baseline.predict_proba(X[val])[:, 1]
    p_base_test = baseline.predict_proba(X[test])[:, 1]

    # --- XGBoost
    spw = float((y[fit] == 0).sum() / max((y[fit] == 1).sum(), 1))
    model = xgb.XGBClassifier(**XGB_PARAMS, scale_pos_weight=min(spw, 10.0))
    t0 = time.time()
    model.fit(X[fit], y[fit], eval_set=[(X[val], y[val])], verbose=False)
    train_secs = time.time() - t0
    p_val = model.predict_proba(X[val])[:, 1]
    p_test = model.predict_proba(X[test])[:, 1]

    review_thr = threshold_for_precision(y[val], p_val, 0.60)
    block_thr = max(threshold_for_precision(y[val], p_val, 0.97), review_thr)
    b_review = threshold_for_precision(y[val], p_base_val, 0.60)
    b_block = max(threshold_for_precision(y[val], p_base_val, 0.97), b_review)

    ft_test = df.loc[test, "fraud_type"]
    amt_test = df.loc[test, "amount"].to_numpy()
    metrics = {
        "data": {
            "transactions": int(len(df)),
            "fraud_rate": round(float(y.mean()), 4),
            "train_txns": int(fit.sum()), "val_txns": int(val.sum()), "test_txns": int(test.sum()),
            "test_period": f"{df.loc[test, 'timestamp'].min():%Y-%m-%d} to {df.loc[test, 'timestamp'].max():%Y-%m-%d}",
        },
        "baseline_logreg": evaluate(y[test], p_base_test, b_review, b_block, ft_test, amt_test),
        "xgboost": evaluate(y[test], p_test, review_thr, block_thr, ft_test, amt_test),
        "train_seconds": round(train_secs, 2),
        "nlp_note_model": nlp_metrics,
    }

    importances = dict(zip(FEATURE_NAMES, model.feature_importances_.round(4).tolist(), strict=True))
    metrics["top_features"] = dict(sorted(importances.items(), key=lambda kv: -kv[1])[:10])

    ARTIFACT_DIR.mkdir(exist_ok=True)
    model.save_model(MODEL_PATH)
    note_model.save(NOTE_MODEL_PATH)
    df.loc[test, ["txn_id", "timestamp", "amount", "channel", "fraud_type", "is_fraud"]].assign(
        p_xgb=p_test.round(6), p_logreg=p_base_test.round(6)
    ).to_csv(TEST_PREDICTIONS_PATH, index=False)
    MODEL_META_PATH.write_text(json.dumps({
        "features": FEATURE_NAMES, "review_threshold": review_thr, "block_threshold": block_thr,
    }, indent=2))
    METRICS_PATH.write_text(json.dumps(metrics, indent=2))
    if verbose:
        print(json.dumps(metrics, indent=2))
    return metrics


class FraudModel:
    """Loads the trained model and scores / explains single transactions."""

    def __init__(self, model_path=MODEL_PATH, meta_path=MODEL_META_PATH, note_model_path=NOTE_MODEL_PATH):
        meta = json.loads(meta_path.read_text())
        self.note_model = NoteClassifier.load(note_model_path)
        self.features = meta["features"]
        self.review_threshold = meta["review_threshold"]
        self.block_threshold = meta["block_threshold"]
        self.booster = xgb.Booster()
        self.booster.load_model(model_path)

    def _dmatrix(self, feats: dict) -> xgb.DMatrix:
        row = np.array([[feats[f] for f in self.features]], dtype=np.float32)
        return xgb.DMatrix(row, feature_names=self.features)

    def score(self, feats: dict) -> float:
        return float(self.booster.predict(self._dmatrix(feats))[0])

    def decision(self, p: float) -> str:
        if p >= self.block_threshold:
            return "BLOCK"
        if p >= self.review_threshold:
            return "REVIEW"
        return "ALLOW"

    def explain(self, feats: dict, top_k: int = 3, note: str = "") -> list[dict]:
        """Top features pushing this transaction towards fraud (SHAP contributions)."""
        contribs = self.booster.predict(self._dmatrix(feats), pred_contribs=True)[0][:-1]
        order = np.argsort(-contribs)[:top_k]
        out = []
        for i in order:
            if contribs[i] <= 0:
                continue
            name, value = self.features[i], float(feats[self.features[i]])
            detail = describe(name, value)
            if name == "note_risk" and note:
                detail = f'"{note}" ({value:.0%} scam-like)'
            out.append({"feature": name, "reason": FEATURE_LABELS[name], "detail": detail,
                        "value": round(value, 3), "impact": round(float(contribs[i]), 3)})
        return out


if __name__ == "__main__":
    train()
