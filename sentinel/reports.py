"""Business reporting: an Excel fraud report and a Power BI star-schema dataset.

    python -m sentinel.reports        # -> reports/UPI_Sentinel_Fraud_Report.xlsx
                                      #    reports/powerbi/*.csv

Excel report: KPI summary built from live formulas (totals and rates recalculate
if analysts edit the data sheets), daily trend with a line chart, fraud by type /
channel / hour with charts, detected rings and the model scorecard.

Power BI: one fact table and three dimension tables (see docs/powerbi.md for the
relationships and DAX measures).
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .config import ACCOUNTS_CSV, METRICS_PATH, RINGS_PATH, ROOT, TEST_PREDICTIONS_PATH
from .data import load_transactions

REPORT_DIR = ROOT / "reports"
EXCEL_PATH = REPORT_DIR / "UPI_Sentinel_Fraud_Report.xlsx"
POWERBI_DIR = REPORT_DIR / "powerbi"

HEADER_FILL = PatternFill("solid", fgColor="1F2A44")
HEADER_FONT = Font(bold=True, color="FFFFFF")
INR = '"₹"#,##,##0'
PCT = "0.00%"
THIN = Border(bottom=Side(style="thin", color="D0D5DD"))


def _table(ws, df: pd.DataFrame, start_row: int = 1, formats: dict | None = None):
    formats = formats or {}
    for j, col in enumerate(df.columns, start=1):
        c = ws.cell(row=start_row, column=j, value=col.replace("_", " ").title())
        c.fill, c.font, c.alignment = HEADER_FILL, HEADER_FONT, Alignment(horizontal="center", wrap_text=True)
    for i, row in enumerate(df.itertuples(index=False), start=start_row + 1):
        for j, val in enumerate(row, start=1):
            if isinstance(val, (np.integer,)):
                val = int(val)
            elif isinstance(val, (np.floating,)):
                val = float(val)
            elif isinstance(val, pd.Timestamp):
                val = val.to_pydatetime()
            c = ws.cell(row=i, column=j, value=val)
            c.border = THIN
            fmt = formats.get(df.columns[j - 1]) or ("#,##0" if isinstance(val, int) else None)
            if fmt:
                c.number_format = fmt
    for j, col in enumerate(df.columns, start=1):
        width = max(len(str(col)), *(len(str(v)) for v in df[col].head(200))) + 3
        ws.column_dimensions[get_column_letter(j)].width = min(max(width, 10), 42)
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)


def build_frames(df: pd.DataFrame, preds: pd.DataFrame | None) -> dict[str, pd.DataFrame]:
    df = df.assign(day=df["timestamp"].dt.normalize(), hour=df["timestamp"].dt.hour,
                   fraud_amount=np.where(df["is_fraud"] == 1, df["amount"], 0.0))
    daily = df.groupby("day").agg(payments=("txn_id", "size"), amount=("amount", "sum"),
                                  fraud_payments=("is_fraud", "sum"),
                                  fraud_amount=("fraud_amount", "sum")).reset_index()
    by_type = (df[df["is_fraud"] == 1].groupby("fraud_type")
               .agg(payments=("txn_id", "size"), amount=("amount", "sum"), avg_amount=("amount", "mean"))
               .reset_index().sort_values("amount", ascending=False))
    by_channel = df.groupby("channel").agg(payments=("txn_id", "size"), fraud_payments=("is_fraud", "sum"),
                                           fraud_amount=("fraud_amount", "sum")).reset_index()
    by_hour = df.groupby("hour").agg(payments=("txn_id", "size"), fraud_payments=("is_fraud", "sum")).reset_index()
    frames = {"daily": daily, "by_type": by_type, "by_channel": by_channel, "by_hour": by_hour}
    if preds is not None:
        meta = json.loads((METRICS_PATH.parent / "model_meta.json").read_text())
        p = preds.assign(flagged=preds["p_xgb"] >= meta["review_threshold"],
                         blocked=preds["p_xgb"] >= meta["block_threshold"])
        frames["model_by_type"] = (p.assign(outcome=p["fraud_type"].replace({"none": "genuine"}))
                                   .groupby("outcome").agg(payments=("txn_id", "size"), flagged=("flagged", "sum"),
                                                           blocked=("blocked", "sum")).reset_index())
    return frames


def write_excel(df: pd.DataFrame, preds: pd.DataFrame | None, rings: list[dict], metrics: dict, path=EXCEL_PATH):
    frames = build_frames(df, preds)
    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"

    # ---- data sheets first (the summary's formulas point at them)
    ws = wb.create_sheet("Daily")
    d = frames["daily"].assign(fraud_rate=0.0)
    _table(ws, d, formats={"day": "dd-mmm-yyyy", "amount": INR, "fraud_amount": INR, "fraud_rate": PCT})
    n = len(d) + 1
    for r in range(2, n + 1):  # live formula, not a pasted number
        ws.cell(row=r, column=6, value=f"=IFERROR(D{r}/B{r},0)").number_format = PCT
    chart = LineChart()
    chart.title, chart.y_axis.title, chart.height, chart.width = "Fraud payments per day", "payments", 8, 18
    chart.add_data(Reference(ws, min_col=4, min_row=1, max_row=n), titles_from_data=True)
    chart.set_categories(Reference(ws, min_col=1, min_row=2, max_row=n))
    ws.add_chart(chart, "H2")

    ws = wb.create_sheet("By fraud type")
    _table(ws, frames["by_type"], formats={"amount": INR, "avg_amount": INR})
    bar = BarChart()
    bar.title, bar.height, bar.width = "Fraud amount by type", 8, 16
    bar.add_data(Reference(ws, min_col=3, min_row=1, max_row=len(frames["by_type"]) + 1), titles_from_data=True)
    bar.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(frames["by_type"]) + 1))
    ws.add_chart(bar, "F2")

    ws = wb.create_sheet("By channel")
    c = frames["by_channel"].assign(fraud_rate=0.0)
    _table(ws, c, formats={"fraud_amount": INR, "fraud_rate": PCT})
    for r in range(2, len(c) + 2):
        ws.cell(row=r, column=5, value=f"=IFERROR(C{r}/B{r},0)").number_format = PCT

    ws = wb.create_sheet("By hour")
    h = frames["by_hour"].assign(fraud_rate=0.0)
    _table(ws, h, formats={"fraud_rate": "0.000%"})
    for r in range(2, len(h) + 2):
        ws.cell(row=r, column=4, value=f"=IFERROR(C{r}/B{r},0)").number_format = "0.000%"
    bar = BarChart()
    bar.title, bar.height, bar.width = "Fraud payments by hour of day", 8, 18
    bar.add_data(Reference(ws, min_col=3, min_row=1, max_row=len(h) + 1), titles_from_data=True)
    bar.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(h) + 1))
    ws.add_chart(bar, "F2")

    if rings:
        ws = wb.create_sheet("Fraud rings")
        rf = pd.DataFrame([{k: r[k] for k in ("ring_id", "pattern", "size", "victims", "suspicious_amount",
                                               "device_links", "top_receiver", "first_seen", "last_seen")}
                           for r in rings])
        _table(ws, rf, formats={"suspicious_amount": INR})

    if "model_by_type" in frames:
        ws = wb.create_sheet("Model scorecard")
        m = frames["model_by_type"].assign(flag_rate=0.0)
        _table(ws, m, formats={"flag_rate": PCT})
        for r in range(2, len(m) + 2):
            ws.cell(row=r, column=5, value=f"=IFERROR(C{r}/B{r},0)").number_format = PCT
        row = len(m) + 4
        ws.cell(row=row, column=1, value="Test-set metrics (XGBoost)").font = Font(bold=True)
        for i, (k, v) in enumerate([(k, v) for k, v in metrics.get("xgboost", {}).items()
                                    if isinstance(v, (int, float))], start=row + 1):
            ws.cell(row=i, column=1, value=k.replace("_", " "))
            ws.cell(row=i, column=2, value=v)

    # ---- summary sheet with formulas over the data sheets
    summary["A1"] = "UPI Sentinel - Fraud Report"
    summary["A1"].font = Font(bold=True, size=16)
    summary["A2"] = (f"Period {df['timestamp'].min():%d %b %Y} to {df['timestamp'].max():%d %b %Y} · "
                     "synthetic data for demonstration")
    summary["A2"].font = Font(italic=True, color="667085")
    rows = [
        ("Total payments", f"=SUM(Daily!B2:B{n})", "#,##0"),
        ("Total value", f"=SUM(Daily!C2:C{n})", INR),
        ("Fraud payments", f"=SUM(Daily!D2:D{n})", "#,##0"),
        ("Fraud value", f"=SUM(Daily!E2:E{n})", INR),
        ("Fraud rate (by count)", "=IFERROR(B6/B4,0)", PCT),
        ("Fraud rate (by value)", "=IFERROR(B7/B5,0)", "0.000%"),
        ("Worst day (fraud payments)", f"=INDEX(Daily!A2:A{n},MATCH(MAX(Daily!D2:D{n}),Daily!D2:D{n},0))",
         "dd-mmm-yyyy"),
        ("Fraud rings detected", len(rings), "#,##0"),
    ]
    xgb = metrics.get("xgboost", {})
    if xgb:
        rows += [("Model PR-AUC (test)", xgb.get("pr_auc"), "0.000"),
                 ("Fraud caught at REVIEW threshold", xgb.get("review_recall"), PCT),
                 ("Fraud value caught", xgb.get("fraud_value_caught_pct"), PCT)]
    for i, (label, value, fmt) in enumerate(rows, start=4):
        summary.cell(row=i, column=1, value=label).font = Font(bold=True)
        cell = summary.cell(row=i, column=2, value=value)
        cell.number_format = fmt
        cell.alignment = Alignment(horizontal="right")
    summary.column_dimensions["A"].width = 36
    summary.column_dimensions["B"].width = 22
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


def write_powerbi(df: pd.DataFrame, accounts: pd.DataFrame, preds: pd.DataFrame | None, out_dir=POWERBI_DIR):
    """Star schema: fact_payments + dim_date + dim_account + dim_channel."""
    out_dir.mkdir(parents=True, exist_ok=True)
    fact = df[["txn_id", "timestamp", "payer_id", "payee_id", "payee_type", "channel", "city", "merchant_category",
               "amount", "is_fraud", "fraud_type"]].copy()
    fact["date_key"] = fact["timestamp"].dt.strftime("%Y%m%d").astype(int)
    fact["hour"] = fact["timestamp"].dt.hour
    if preds is not None:
        meta = json.loads((METRICS_PATH.parent / "model_meta.json").read_text())
        p = preds[["txn_id", "p_xgb"]].rename(columns={"p_xgb": "fraud_score"})
        p["decision"] = np.select([p["fraud_score"] >= meta["block_threshold"],
                                   p["fraud_score"] >= meta["review_threshold"]], ["BLOCK", "REVIEW"], "ALLOW")
        fact = fact.merge(p, on="txn_id", how="left")
        fact["decision"] = fact["decision"].fillna("NOT SCORED (training period)")
    fact.to_csv(out_dir / "fact_payments.csv", index=False)

    days = pd.date_range(df["timestamp"].min().normalize(), df["timestamp"].max().normalize(), freq="D")
    pd.DataFrame({"date_key": days.strftime("%Y%m%d").astype(int), "date": days.date, "day_name": days.day_name(),
                  "week": days.isocalendar().week.to_numpy(), "is_weekend": days.dayofweek >= 5}
                 ).to_csv(out_dir / "dim_date.csv", index=False)
    accounts.assign(account_kind=np.where(accounts["account_type"] == "merchant", "merchant", "customer"))[
        ["account_id", "account_kind", "home_city", "created_at"]].to_csv(out_dir / "dim_account.csv", index=False)
    pd.DataFrame({"channel": ["qr", "intent", "collect"],
                  "channel_name": ["QR scan", "Pay to UPI ID", "Collect request"],
                  "initiated_by": ["payer", "payer", "payee"]}).to_csv(out_dir / "dim_channel.csv", index=False)
    return out_dir


def main():
    df = load_transactions()
    accounts = pd.read_csv(ACCOUNTS_CSV)
    preds = pd.read_csv(TEST_PREDICTIONS_PATH) if TEST_PREDICTIONS_PATH.exists() else None
    rings = json.loads(RINGS_PATH.read_text()) if RINGS_PATH.exists() else []
    metrics = json.loads(METRICS_PATH.read_text()) if METRICS_PATH.exists() else {}
    print("Excel  ->", write_excel(df, preds, rings, metrics))
    print("PowerBI->", write_powerbi(df, accounts, preds))


if __name__ == "__main__":
    main()
