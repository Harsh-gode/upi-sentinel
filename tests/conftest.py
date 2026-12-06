import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sentinel.config import MODEL_PATH, TRANSACTIONS_CSV  # noqa: E402


@pytest.fixture(scope="session")
def trained_model():
    """Make sure data and a trained model exist (builds a small one if missing)."""
    if not TRANSACTIONS_CSV.exists() or not MODEL_PATH.exists():
        from sentinel.config import ACCOUNTS_CSV, DATA_DIR, SimConfig
        from sentinel.model import train
        from sentinel.simulator import Simulator

        txns, accounts = Simulator(SimConfig(n_users=1500, n_merchants=200)).run()
        DATA_DIR.mkdir(exist_ok=True)
        txns.to_csv(TRANSACTIONS_CSV, index=False)
        accounts.to_csv(ACCOUNTS_CSV, index=False)
        train(verbose=False)
    return MODEL_PATH
