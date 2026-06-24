import pandas as pd
import pytest

from chanback.chanlun.audit import audit_signals
from chanback.chanlun.types import Center, Fractal, Pen
from chanback.strategy.chanlun_strategy import detect_divergence_exit, detect_second_buy, detect_third_buy, make_signal


def _fr(kind, minute, price, idx=0, confirm_offset=1):
    ts = pd.Timestamp(f"2024-01-02T14:{minute:02d}:00+00:00")
    return Fractal(kind, ts, ts + pd.Timedelta(minutes=confirm_offset), price, idx)


def _pen(start, end, direction, macd_area=100.0):
    return Pen(start, end, direction, min(start.price, end.price), max(start.price, end.price), start.confirm_ts, end.confirm_ts, macd_area)


def _center():
    return Center(pd.Timestamp("2024-01-02T14:00:00+00:00"), pd.Timestamp("2024-01-02T14:20:00+00:00"), 100, 110, 3, pd.Timestamp("2024-01-02T14:20:00+00:00"))


def test_third_buy_rejected_without_breakout():
    breakout = _pen(_fr("bottom", 25, 105), _fr("top", 30, 109), "up")
    pullback = _fr("bottom", 35, 108)
    confirm = _pen(_fr("bottom", 35, 108), _fr("top", 40, 112), "up")

    assert detect_third_buy(_center(), breakout, pullback, confirm, 5, pd.Timestamp("2024-01-02T14:40:00+00:00")) is None


def test_third_buy_emits_with_complete_evidence_and_passes_audit():
    breakout = _pen(_fr("bottom", 25, 105), _fr("top", 30, 115), "up")
    pullback = _fr("bottom", 35, 111)
    confirm = _pen(_fr("bottom", 35, 111), _fr("top", 40, 116), "up")
    sig = detect_third_buy(_center(), breakout, pullback, confirm, 5, pd.Timestamp("2024-01-02T14:41:00+00:00"))

    assert sig is not None
    assert sig.price_level == 110
    assert sig.stop_level == 111
    assert len(sig.evidence) == 4
    assert audit_signals([sig]) == []


def test_second_buy_rejected_in_downtrend():
    prev = _pen(_fr("top", 0, 120), _fr("bottom", 5, 100), "down", 100)
    cur = _pen(_fr("top", 10, 118), _fr("bottom", 15, 98), "down", 60)
    bottom = _fr("bottom", 15, 98)
    confirm = _pen(_fr("bottom", 15, 98), _fr("top", 20, 105), "up")

    assert detect_second_buy(None, "downtrend", prev, cur, bottom, confirm, 0.8, pd.Timestamp("2024-01-02T14:20:00+00:00")) is None


def test_second_buy_price_level_is_stop_anchor_not_zg():
    prev = _pen(_fr("top", 0, 120), _fr("bottom", 5, 100), "down", 100)
    cur = _pen(_fr("top", 10, 118), _fr("bottom", 15, 98), "down", 60)
    bottom = _fr("bottom", 15, 98)
    confirm = _pen(_fr("bottom", 15, 98), _fr("top", 20, 105), "up")
    sig = detect_second_buy(_center(), "range", prev, cur, bottom, confirm, 0.8, pd.Timestamp("2024-01-02T14:22:00+00:00"))

    assert sig is not None
    assert sig.price_level == 98
    assert sig.price_level == sig.stop_level


def test_divergence_exit_emits_on_bearish_divergence():
    prev = _pen(_fr("bottom", 0, 100), _fr("top", 5, 115), "up", 100)
    cur = _pen(_fr("bottom", 10, 108), _fr("top", 15, 118), "up", 55)

    sig = detect_divergence_exit(prev, cur, 0.8, pd.Timestamp("2024-01-02T14:16:00+00:00"))

    assert sig is not None
    assert sig.kind == "divergence_exit"


def test_make_signal_rejects_strategy_without_evidence():
    with pytest.raises(ValueError, match="evidence"):
        make_signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100, 99, "x", (), "strategy")


def test_make_signal_allows_monkey_without_evidence():
    sig = make_signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100, 99, "monkey", (), "monkey")

    assert sig.source == "monkey"
