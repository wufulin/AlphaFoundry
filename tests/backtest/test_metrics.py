import pandas as pd
import pytest

from chanback.backtest.metrics import compute_metrics
from chanback.backtest.orders import BacktestResult, Trade


def test_metrics_known_values():
    idx = pd.date_range("2024-01-02T14:30:00+00:00", periods=4, freq="B")
    equity = pd.Series([100000, 110000, 105000, 120000], index=idx, name="equity")
    result = BacktestResult(
        trades=[
            Trade("TSLA", idx[0], 100, idx[1], 110, 10, "time_flat", idx[0], "third_buy", 100, 1000, 1440),
            Trade("TSLA", idx[1], 100, idx[2], 95, 10, "stop_loss", idx[1], "third_buy", -50, -500, 1440),
        ],
        equity_curve=equity,
        cash_curve=equity,
        commission_paid=2,
        slippage_paid=1,
        skipped_entry_signals=0,
        signal_count=2,
    )
    bars = pd.DataFrame({"ts": idx, "open": [100, 110, 105, 120], "close": [100, 110, 105, 120]})

    metrics = compute_metrics(result, bars, 100000)

    assert metrics["trade_count"] == 2
    assert metrics["win_rate"] == 0.5
    assert metrics["profit_factor"] == 2.0
    assert metrics["max_drawdown"] == pytest.approx(-0.04545454545)
    assert metrics["benchmark_buy_hold_return"] == pytest.approx(0.2)
