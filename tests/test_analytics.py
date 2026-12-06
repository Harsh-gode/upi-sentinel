import numpy as np
import pandas as pd
from openpyxl import load_workbook

from sentinel.forecast import forecast
from sentinel.nlp import NoteClassifier
from sentinel.reports import write_excel, write_powerbi


def test_note_classifier_learns_scam_wording():
    genuine = ["dinner split", "rent", "groceries", "petrol share", "bday gift", "movie tickets", "fees", ""] * 30
    scams = ["kyc update charges urgent", "refund processing fee", "lottery prize tax", "job registration fee"] * 15
    model = NoteClassifier().fit(genuine + scams, [0] * len(genuine) + [1] * len(scams))
    assert model("KYC update charges") > 0.5 > model("dinner split")
    assert model("") == 0.0 and model("   ") == 0.0
    assert model("Refund  PROCESSING fee") == model("refund processing fee")  # normalised + cached


def test_ridge_forecast_beats_naive_on_seasonal_series():
    idx = pd.date_range("2026-11-01", periods=30 * 24, freq="h")
    rng = np.random.default_rng(0)
    series = pd.Series(500 + 300 * np.sin(2 * np.pi * (idx.hour - 9) / 24) + rng.normal(0, 25, len(idx)), index=idx)
    metrics, frame = forecast(series, train_days=21)
    assert metrics["ridge"]["r2"] > 0.9
    assert metrics["ridge"]["mae"] < metrics["baseline_same_hour_yesterday"]["mae"]
    assert len(frame) == 9 * 24


def _small_data():
    from sentinel.config import SimConfig
    from sentinel.simulator import Simulator

    return Simulator(SimConfig(n_users=300, n_merchants=50, days=6, n_ato_victims=10, n_collect_scams=10)).run()


def test_excel_report_has_formulas_and_charts(tmp_path):
    txns, _ = _small_data()
    path = write_excel(txns, None, [], {}, path=tmp_path / "report.xlsx")
    wb = load_workbook(path)
    assert {"Summary", "Daily", "By fraud type", "By channel", "By hour"} <= set(wb.sheetnames)
    assert wb["Summary"]["B4"].value.startswith("=SUM(Daily!B2")
    assert wb["Daily"]["F2"].value == "=IFERROR(D2/B2,0)"
    assert wb["Daily"]._charts and wb["By hour"]._charts


def test_powerbi_star_schema(tmp_path):
    txns, accounts = _small_data()
    out = write_powerbi(txns, accounts, None, out_dir=tmp_path)
    fact = pd.read_csv(out / "fact_payments.csv")
    dates = pd.read_csv(out / "dim_date.csv")
    accs = pd.read_csv(out / "dim_account.csv")
    assert set(fact["date_key"]) <= set(dates["date_key"])
    assert set(fact["payer_id"]) <= set(accs["account_id"])
    assert set(fact["channel"]) <= set(pd.read_csv(out / "dim_channel.csv")["channel"])
