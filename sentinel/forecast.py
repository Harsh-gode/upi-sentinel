"""Regression: forecasting hourly workload for the fraud-operations team.

How many payments and how much fraud should we expect each hour tomorrow? The
answer sets analyst rosters and alerting capacity.

Model: Ridge regression on calendar features (hour-of-day and day-of-week
harmonics, weekend flag) plus lagged values (same hour yesterday, same hour last
week, trailing 24-hour mean). Compared against two naive baselines; trained on
the first 3 weeks, tested on the final 9 days.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from .config import ARTIFACT_DIR, METRICS_PATH, TRAIN_DAYS
from .data import load_transactions

FORECAST_PATH = ARTIFACT_DIR / "forecast.csv"


def hourly_series(df: pd.DataFrame) -> pd.DataFrame:
    hours = df.set_index("timestamp").resample("1h")
    out = pd.DataFrame({"payments": hours.size(), "fraud": hours["is_fraud"].sum(),
                        "amount": hours["amount"].sum()})
    return out.asfreq("1h", fill_value=0)


def make_features(series: pd.Series) -> pd.DataFrame:
    idx = series.index
    X = pd.DataFrame(index=idx)
    for k in (1, 2, 3):
        X[f"hod_sin{k}"] = np.sin(2 * np.pi * k * idx.hour / 24)
        X[f"hod_cos{k}"] = np.cos(2 * np.pi * k * idx.hour / 24)
    X["dow_sin"] = np.sin(2 * np.pi * idx.dayofweek / 7)
    X["dow_cos"] = np.cos(2 * np.pi * idx.dayofweek / 7)
    X["weekend"] = (idx.dayofweek >= 5).astype(float)
    X["lag_24h"] = series.shift(24)
    X["lag_168h"] = series.shift(168).fillna(series.shift(24))
    X["mean_prev_24h"] = series.shift(24).rolling(24, min_periods=1).mean()
    return X


def forecast(series: pd.Series, train_days: int = TRAIN_DAYS) -> tuple[dict, pd.DataFrame]:
    X = make_features(series)
    ok = X["lag_24h"].notna()
    X, y = X[ok], series[ok]
    cutoff = series.index.min().normalize() + pd.Timedelta(days=train_days)
    train, test = X.index < cutoff, X.index >= cutoff

    model = make_pipeline(StandardScaler(), Ridge(alpha=1.0)).fit(X[train], y[train])
    pred = np.clip(model.predict(X[test]), 0, None)
    naive_yesterday = X.loc[test, "lag_24h"]
    hour_means = y[train].groupby(y[train].index.hour).mean()
    naive_hour_mean = hour_means.reindex(y[test].index.hour).to_numpy()

    def scores(p):
        return {"mae": round(float(mean_absolute_error(y[test], p)), 3),
                "rmse": round(float(np.sqrt(mean_squared_error(y[test], p))), 3),
                "r2": round(float(r2_score(y[test], p)), 3)}

    metrics = {"ridge": scores(pred), "baseline_same_hour_yesterday": scores(naive_yesterday),
               "baseline_hour_of_day_mean": scores(naive_hour_mean)}
    frame = pd.DataFrame({"actual": y[test], "ridge": pred.round(2), "same_hour_yesterday": naive_yesterday},
                         index=y[test].index)
    return metrics, frame


def main():
    df = load_transactions()
    hourly = hourly_series(df)
    results, frames = {}, []
    for target in ("payments", "fraud"):
        m, f = forecast(hourly[target])
        results[target] = m
        frames.append(f.add_prefix(f"{target}_"))
    pd.concat(frames, axis=1).rename_axis("hour").to_csv(FORECAST_PATH)
    print(json.dumps(results, indent=2))
    metrics = json.loads(METRICS_PATH.read_text()) if METRICS_PATH.exists() else {}
    metrics["workload_forecast"] = results
    METRICS_PATH.write_text(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
