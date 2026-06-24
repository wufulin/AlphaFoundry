import json
from pathlib import Path

import pandas as pd

from chanback.pipeline import run_pipeline


def test_pipeline_smoke_produces_real_trades(tmp_path: Path):
    ts = pd.date_range("2024-01-02T14:30:00+00:00", periods=80, freq="min")
    close = [100 + i * 0.2 for i in range(80)]
    bars = pd.DataFrame({"symbol": "TSLA", "ts": ts, "open": close, "high": [x + 1 for x in close], "low": [x - 1 for x in close], "close": close, "volume": 1000})
    input_path = tmp_path / "bars.parquet"
    out_dir = tmp_path / "out"
    bars.to_parquet(input_path)
    config = {
        "portfolio": {"initial_cash": 100000, "risk_per_trade": 0.01},
        "chanlun": {"stop_buffer_bps": 0, "max_holding_days": 1, "min_merged_bars_between_fractals": 1, "tolerance_bps": 5, "divergence_ratio": 0.8},
        "costs": {"slippage_bps": 0, "commission_per_share": 0, "minimum_commission": 0, "gap_slip_bps": 0},
        "backtest": {"closed": "left", "bar_label": "left", "no_new_after_min": None, "force_flat_min": None},
    }

    result = run_pipeline(input_path, out_dir, "TSLA", 100000, config)
    metrics = json.loads((out_dir / "metrics.json").read_text())

    assert result.trade_count >= 1
    assert metrics["trade_count"] == result.trade_count
