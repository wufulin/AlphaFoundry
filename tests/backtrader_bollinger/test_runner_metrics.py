import pandas as pd
import pytest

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
        "annualized_volatility",
        "buy_hold_volatility",
        "market_beta",
        "annualized_alpha",
        "beta_adjusted_information_ratio",
        "volatility_matched_buy_hold_return",
        "volatility_matched_excess_return",
    ):
        assert key in metrics
    assert metrics["trade_count"] == 2
    assert metrics["commission_paid"] == 2.0
    assert metrics["slippage_paid"] == 5.0


def test_metrics_separate_signal_alpha_from_market_exposure():
    dates = pd.date_range("2020-01-02", periods=8, freq="B", tz="UTC")
    market_returns = pd.Series([0.0, 0.02, -0.01, 0.03, -0.02, 0.01, 0.015, -0.005], index=dates)
    closes = 100 * (1 + market_returns).cumprod()
    bars = pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": dates,
            "open": closes,
            "high": closes + 1,
            "low": closes - 1,
            "close": closes,
            "volume": 10000,
        }
    )
    strategy_returns = market_returns * 0.4
    equity = 100000 * (1 + strategy_returns).cumprod()

    metrics = compute_strategy_metrics(equity, [], bars, 100000, 0.0, 0.0)

    assert metrics["market_beta"] == pytest.approx(0.4)
    assert metrics["annualized_alpha"] == pytest.approx(0.0, abs=1e-12)
    assert metrics["volatility_matched_excess_return"] == pytest.approx(0.0, abs=1e-12)
    assert metrics["information_ratio"] != 0.0


def test_metrics_detect_positive_beta_adjusted_alpha():
    dates = pd.date_range("2020-01-02", periods=10, freq="B", tz="UTC")
    market_returns = pd.Series(
        [0.0, 0.02, -0.01, 0.03, -0.02, 0.01, 0.015, -0.005, 0.01, -0.015],
        index=dates,
    )
    residual = pd.Series([0.0, 0.002, 0.001, 0.003, 0.001, 0.002, 0.001, 0.003, 0.002, 0.001], index=dates)
    closes = 100 * (1 + market_returns).cumprod()
    bars = pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": dates,
            "open": closes,
            "high": closes + 1,
            "low": closes - 1,
            "close": closes,
            "volume": 10000,
        }
    )
    equity = 100000 * (1 + market_returns * 0.25 + residual).cumprod()

    metrics = compute_strategy_metrics(equity, [], bars, 100000, 0.0, 0.0)

    assert metrics["market_beta"] == pytest.approx(0.25, abs=0.05)
    assert metrics["annualized_alpha"] > 0
    assert metrics["beta_adjusted_information_ratio"] > 0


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
    for name in ("no_volume", "no_bandwidth", "long_only", "donchian"):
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
