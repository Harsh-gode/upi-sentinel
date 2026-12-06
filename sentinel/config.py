"""Central configuration. Paths and tunable constants live here."""

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
ARTIFACT_DIR = ROOT / "artifacts"

TRANSACTIONS_CSV = DATA_DIR / "transactions.csv"
ACCOUNTS_CSV = DATA_DIR / "accounts.csv"
MODEL_PATH = ARTIFACT_DIR / "xgb_model.json"
MODEL_META_PATH = ARTIFACT_DIR / "model_meta.json"
METRICS_PATH = ARTIFACT_DIR / "metrics.json"
RINGS_PATH = ARTIFACT_DIR / "rings.json"
NOTE_MODEL_PATH = ARTIFACT_DIR / "note_model.joblib"
TEST_PREDICTIONS_PATH = ARTIFACT_DIR / "test_predictions.csv.gz"


@dataclass(frozen=True)
class SimConfig:
    n_users: int = 8000
    n_merchants: int = 900
    days: int = 30
    start: str = "2026-11-01"
    avg_txns_per_user_per_day: float = 1.6
    # fraud volumes
    n_mule_rings: int = 12
    mule_ring_size: tuple = (4, 8)
    n_ato_victims: int = 260
    n_collect_scams: int = 320
    n_cycling_groups: int = 15
    seed: int = 42


# Decision thresholds on the fraud probability (overwritten by tuned values in model_meta.json)
REVIEW_THRESHOLD = 0.30
BLOCK_THRESHOLD = 0.80

# Time-based split: train on the first N days, test on the rest
TRAIN_DAYS = 21
