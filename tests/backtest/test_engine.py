import pandas as pd
import pytest

from chanback.backtest.engine import run_backtest
from chanback.strategy.chanlun_strategy import make_signal


def _bars(rows):
    return pd.DataFrame(rows)


def _signal(ts, stop):
    return make_signal("third_buy", pd.Timestamp(ts), 100.0, stop, "test", (), "system")


def test_stop_loss_fills_at_stop_when_no_gap():
    bars = _bars(
        [
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:30:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100.5, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:31:00+00:00"), "open": 101, "high": 102, "low": 100, "close": 101, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:32:00+00:00"), "open": 101, "high": 101, "low": 95, "close": 95, "volume": 1000},
        ]
    )

    res = run_backtest(bars, [_signal("2024-01-02T14:30:00+00:00", 96)], [], 100000, 0.01, 0, 0, 0, 0, gap_slip_bps=0)

    assert res.trades[0].entry_price == 101
    assert res.trades[0].exit_reason == "stop_loss"
    assert res.trades[0].exit_price == 96


def test_stop_loss_uses_open_on_gap_down_and_applies_gap_slip():
    bars = _bars(
        [
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:30:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100.5, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:31:00+00:00"), "open": 101, "high": 102, "low": 100, "close": 101, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-03T14:30:00+00:00"), "open": 90, "high": 91, "low": 89, "close": 90, "volume": 1000},
        ]
    )

    res = run_backtest(bars, [_signal("2024-01-02T14:30:00+00:00", 96)], [], 100000, 0.01, 0, 0, 0, 0, gap_slip_bps=10)

    assert res.trades[0].exit_price == pytest.approx(90 * 0.999)


def test_trade_pnl_deducts_entry_and_exit_commission():
    bars = _bars(
        [
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:30:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100.5, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:31:00+00:00"), "open": 101, "high": 102, "low": 100, "close": 101, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:32:00+00:00"), "open": 101, "high": 101, "low": 95, "close": 95, "volume": 1000},
        ]
    )

    res = run_backtest(bars, [_signal("2024-01-02T14:30:00+00:00", 96)], [], 100000, 0.01, 0, 0, 0, 1, gap_slip_bps=0)

    assert res.trades[0].pnl == pytest.approx(-1002)


def test_inverted_stop_rejects_signal_and_records_skip():
    bars = _bars(
        [
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:30:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100.5, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:31:00+00:00"), "open": 101, "high": 102, "low": 100, "close": 101, "volume": 1000},
        ]
    )

    res = run_backtest(bars, [_signal("2024-01-02T14:30:00+00:00", 105)], [], 100000, 0.01, 0, 0, 0, 0)

    assert len(res.trades) == 0
    assert res.signal_count == 1
    assert res.skipped_entry_signals == 1


def test_signal_skipped_when_insufficient_cash():
    bars = _bars(
        [
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:30:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100.5, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:31:00+00:00"), "open": 300, "high": 301, "low": 100, "close": 300, "volume": 1000},
        ]
    )

    res = run_backtest(bars, [_signal("2024-01-02T14:30:00+00:00", 99)], [], 200, 0.5, 0, 0, 0, 0)

    assert len(res.trades) == 0
    assert res.skipped_entry_signals == 1


def test_time_flat_after_max_holding_days_and_equity_curve_matches_bars():
    bars = _bars(
        [
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:30:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-02T14:31:00+00:00"), "open": 100, "high": 101, "low": 99, "close": 100, "volume": 1000},
            {"symbol": "TSLA", "ts": pd.Timestamp("2024-01-03T14:30:00+00:00"), "open": 105, "high": 106, "low": 104, "close": 105, "volume": 1000},
        ]
    )

    res = run_backtest(bars, [_signal("2024-01-02T14:30:00+00:00", 95)], [], 100000, 0.01, 0, 0, 0, 0, max_holding_days=1, gap_slip_bps=0)

    assert len(res.equity_curve) == len(bars)
    assert res.trades[0].exit_reason == "time_flat"
    assert res.trades[0].exit_ts.date().isoformat() == "2024-01-03"
