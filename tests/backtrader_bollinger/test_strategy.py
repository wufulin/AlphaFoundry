import pandas as pd

from chanback.backtrader_bollinger.runner import run_single_backtest


def _breakout_bars(direction: str = "long", volume_ok: bool = True) -> pd.DataFrame:
    rows = []
    for i in range(90):
        ts = pd.Timestamp("2020-01-02", tz="UTC") + pd.Timedelta(days=i)
        if i < 70:
            close = 100.0 + (i % 3 - 1) * 0.08
        elif direction == "long":
            close = 100.0 + (i - 69) * 2.0
        else:
            close = 100.0 - (i - 69) * 2.0
        volume = 5000 if i == 70 and volume_ok else 1000
        rows.append(
            {
                "symbol": "TSLA",
                "ts": ts,
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": volume,
            }
        )
    return pd.DataFrame(rows)


def _breakout_then_drop_bars() -> pd.DataFrame:
    bars = _breakout_bars("long", True)
    for i in range(75, len(bars)):
        close = 80.0 - (i - 75)
        bars.loc[i, ["open", "high", "low", "close"]] = [close, close + 1, close - 1, close]
    return bars


def _breakout_with_prior_volume_spike() -> pd.DataFrame:
    bars = _breakout_bars("long", True)
    bars.loc[60, "volume"] = 1_000_000
    return bars


def _countertrend_short_breakout_bars() -> pd.DataFrame:
    rows = []
    for i in range(75):
        ts = pd.Timestamp("2020-01-02", tz="UTC") + pd.Timedelta(days=i)
        close = 80.0 + i * 0.3 if i < 70 else 101.0 + (i - 70) * 0.2
        if i == 70:
            close = 90.0
        rows.append(
            {
                "symbol": "TSLA",
                "ts": ts,
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": 5000 if i == 70 else 1000,
            }
        )
    return pd.DataFrame(rows)


def _params(**overrides):
    params = {
        "bb_period": 20,
        "bb_devfactor": 1.5,
        "bandwidth_lookback": 30,
        "bandwidth_quantile": 0.25,
        "volume_sma_period": 20,
        "volume_multiplier": 1.2,
        "atr_period": 14,
        "stop_loss_atr": 2.0,
        "trailing_atr": 3.0,
        "take_profit_atr": None,
        "max_holding_days": 20,
        "breakout_buffer_bps": 0,
        "risk_per_trade": 0.01,
        "max_position_pct": 0.95,
        "min_trade_shares": 1,
        "allow_short": True,
        "volume_winsorize_quantile": None,
    }
    params.update(overrides)
    return params


def test_upper_breakout_with_volume_enters_long():
    result = run_single_backtest(
        _breakout_bars("long", True),
        _params(),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert any(t["side"] == "long" for t in result.trades)
    assert any(s["signal_type"] == "long_entry" for s in result.signals)


def test_lower_breakout_with_short_enabled_enters_short():
    result = run_single_backtest(
        _breakout_bars("short", True),
        _params(),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert any(t["side"] == "short" for t in result.trades)
    assert any(s["signal_type"] == "short_entry" for s in result.signals)


def test_lower_breakout_with_short_disabled_records_rejected_signal():
    result = run_single_backtest(
        _breakout_bars("short", True),
        _params(allow_short=False),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert not any(t["side"] == "short" for t in result.trades)
    assert any(s["signal_type"] == "short_rejected" for s in result.signals)


def test_volume_filter_blocks_breakout():
    result = run_single_backtest(
        _breakout_bars("long", False),
        _params(),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert result.trades == []
    assert any(s["signal_type"] == "volume_rejected" for s in result.signals)


def test_volume_off_allows_breakout_without_confirmation():
    result = run_single_backtest(
        _breakout_bars("long", False),
        _params(volume_confirmation="off"),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert any(t["side"] == "long" for t in result.trades)


def test_volume_zscore_confirms_positive_volume_surprise():
    result = run_single_backtest(
        _breakout_bars("long", True),
        _params(volume_confirmation="zscore", volume_zscore_threshold=0.5),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert any(t["side"] == "long" for t in result.trades)


def test_short_trend_gate_rejects_lower_breakout_during_rising_slow_trend():
    result = run_single_backtest(
        _countertrend_short_breakout_bars(),
        _params(
            bandwidth_lookback=1,
            bandwidth_quantile=1.0,
            trend_filter="short_sma",
            trend_period=30,
            trend_slope_lookback=5,
        ),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert not any(t["side"] == "short" for t in result.trades)
    assert any(s["signal_type"] == "trend_rejected" for s in result.signals)


def test_volume_winsorize_caps_prior_spike_for_confirmation():
    without_cap = run_single_backtest(
        _breakout_with_prior_volume_spike(),
        _params(volume_multiplier=1.0, volume_winsorize_quantile=None),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )
    with_cap = run_single_backtest(
        _breakout_with_prior_volume_spike(),
        _params(volume_multiplier=1.0, volume_winsorize_quantile=0.8),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    assert without_cap.trades == []
    assert any(s["signal_type"] == "volume_rejected" for s in without_cap.signals)
    assert any(t["side"] == "long" for t in with_cap.trades)


def test_closed_trade_records_pnl_and_holding_days():
    result = run_single_backtest(
        _breakout_bars("long", True),
        _params(max_holding_days=3),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    closed = [trade for trade in result.trades if trade["exit_reason"]]

    assert closed
    assert closed[0]["pnl"] != 0
    assert closed[0]["holding_days"] >= 1


def test_atr_stop_records_stop_exit():
    result = run_single_backtest(
        _breakout_then_drop_bars(),
        _params(max_holding_days=60, stop_loss_atr=0.5, trailing_atr=0.5),
        initial_cash=100000,
        commission_per_share=0,
        minimum_commission=0,
        slippage_bps=0,
    )

    exit_reasons = {trade["exit_reason"] for trade in result.trades if trade["exit_reason"]}

    assert exit_reasons & {"long_stop", "long_trailing_stop"}


def test_commission_is_recorded_in_trade_and_metrics():
    result = run_single_backtest(
        _breakout_bars("long", True),
        _params(max_holding_days=3),
        initial_cash=100000,
        commission_per_share=0.01,
        minimum_commission=1.0,
        slippage_bps=0,
    )
    closed = [trade for trade in result.trades if trade["exit_reason"]]

    assert result.metrics["commission_paid"] > 0
    assert closed[0]["entry_commission"] > 0
    assert closed[0]["exit_commission"] > 0
