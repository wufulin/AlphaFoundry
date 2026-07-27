import pandas as pd
import pytest

from chanback.backtrader_bollinger.config import load_bollinger_config
from chanback.backtrader_bollinger.governance import (
    build_experiment_manifest,
    register_experiment,
)


def test_ledger_rejects_tampered_manifest_with_reused_experiment_id(tmp_path):
    timestamps = pd.date_range("2015-01-02", "2021-12-31", freq="B", tz="UTC")
    bars = pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": timestamps,
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 10000.0,
        }
    )
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    manifest = build_experiment_manifest(bars, config)
    ledger = tmp_path / "experiments.jsonl"
    register_experiment(ledger, manifest)

    tampered = {**manifest, "candidate_set_fingerprint": "tampered"}

    with pytest.raises(ValueError, match="does not match the registered manifest"):
        register_experiment(ledger, tampered)
