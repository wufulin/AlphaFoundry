import numpy as np
import pandas as pd

from chanback.backtest.walkforward import _generate_windows, summarize_walk_forward, walk_forward


def test_window_count_matches_span():
    windows = _generate_windows(pd.Timestamp("2024-01-01T00:00:00+00:00"), pd.Timestamp("2024-07-01T00:00:00+00:00"), 2, 2)

    assert len(windows) == 3


def test_walk_forward_returns_per_window_metrics():
    bars = pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": pd.date_range("2024-01-02T14:30:00+00:00", periods=600, freq="min"),
            "open": np.linspace(100, 120, 600),
            "high": np.linspace(101, 121, 600),
            "low": np.linspace(99, 119, 600),
            "close": np.linspace(100, 120, 600),
            "volume": 1000,
        }
    )
    config = {"portfolio": {"initial_cash": 100000, "risk_per_trade": 0.01}, "chanlun": {"stop_buffer_bps": 0}, "costs": {"slippage_bps": 0, "commission_per_share": 0, "minimum_commission": 0}}

    wf = walk_forward(bars, [], [], config, test_months=1, step_months=1, min_bars_per_window=10)

    assert len(wf) >= 1
    assert all("total_return" in item and "window_start" in item for item in wf)


def test_summarize_flags_inconsistency():
    metrics = [
        {"total_return": 0.1, "sharpe": 1, "max_drawdown": -0.05, "window_trade_count": 5},
        {"total_return": -0.1, "sharpe": -1, "max_drawdown": -0.15, "window_trade_count": 5},
        {"total_return": -0.05, "sharpe": -0.5, "max_drawdown": -0.1, "window_trade_count": 5},
    ]

    summary = summarize_walk_forward(metrics, positive_window_threshold=0.6)

    assert summary["return_consistency"] == "fail"
