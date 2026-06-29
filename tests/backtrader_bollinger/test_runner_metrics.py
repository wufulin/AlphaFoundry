import pandas as pd

from chanback.backtrader_bollinger.metrics import compute_strategy_metrics
from chanback.backtrader_bollinger.runner import run_benchmark


def _trend_bars() -> pd.DataFrame:
    rows = []
    for i in range(120):
        close = 50 + i * 0.5
        ts = pd.Timestamp("2020-01-02", tz="UTC") + pd.Timedelta(days=i)
        rows.append(
            {
                "symbol": "TSLA",
                "ts": ts,
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": 10000,
            }
        )
    return pd.DataFrame(rows)


def test_metrics_include_required_fields():
    equity = pd.Series([100000, 101000, 99000, 105000], index=pd.date_range("2020-01-01", periods=4, tz="UTC"))
    trades = [
        {"pnl": 1000, "gross_value": 50000, "side": "long"},
        {"pnl": -500, "gross_value": 40000, "side": "short"},
    ]

    metrics = compute_strategy_metrics(
        equity,
        trades,
        _trend_bars(),
        100000,
        commission_paid=2.0,
        slippage_paid=5.0,
    )

    for key in (
        "annual_return",
        "total_return",
        "ending_equity",
        "max_drawdown",
        "sharpe",
        "calmar",
        "win_rate",
        "profit_factor",
        "average_pnl",
        "trade_count",
        "turnover",
        "buy_hold_return",
        "excess_return",
        "information_ratio",
    ):
        assert key in metrics
    assert metrics["trade_count"] == 2
    assert metrics["commission_paid"] == 2.0
    assert metrics["slippage_paid"] == 5.0


def test_buy_hold_benchmark_uses_same_initial_cash():
    result = run_benchmark(
        "buy_hold",
        _trend_bars(),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert result.metrics["ending_equity"] > 100000
    assert result.metrics["trade_count"] == 1


def test_named_benchmark_variants_are_labeled():
    for name in ("no_volume", "no_bandwidth", "donchian"):
        result = run_benchmark(
            name,
            _trend_bars(),
            initial_cash=100000,
            commission_per_share=0,
            minimum_commission=0,
            slippage_bps=0,
            donchian_period=10,
        )

        assert result.metrics["benchmark_name"] == name
