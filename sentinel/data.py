"""Loading the transaction data consistently (empty notes stay empty strings, not NaN)."""

import pandas as pd

from .config import TRANSACTIONS_CSV


def load_transactions(path=TRANSACTIONS_CSV) -> pd.DataFrame:
    df = pd.read_csv(path, parse_dates=["timestamp"], keep_default_na=False,
                     dtype={"note": str, "merchant_category": str})
    for col in ("note", "merchant_category"):
        if col not in df:
            df[col] = ""
    return df
