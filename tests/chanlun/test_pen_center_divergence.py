import pandas as pd
import pytest

from chanback.chanlun.center import build_centers_with_invariants
from chanback.chanlun.divergence import has_bullish_divergence
from chanback.chanlun.macd import macd_histogram, pen_power
from chanback.chanlun.pen import build_pens
from chanback.chanlun.types import Fractal, Pen


def _fr(kind, minute, price, idx):
    ts = pd.Timestamp(f"2024-01-02T14:{minute:02d}:00+00:00")
    return Fractal(kind, ts, ts + pd.Timedelta(minutes=1), price, idx)


def _pen(start, end, direction, low, high, area=100):
    return Pen(start, end, direction, low, high, start.confirm_ts, end.confirm_ts, area)


def test_build_pens_alternates_fractals_and_sets_macd_area():
    fractals = [
        _fr("bottom", 30, 100, 0),
        _fr("top", 31, 110, 1),
        _fr("bottom", 32, 101, 2),
    ]

    pens = build_pens(fractals, min_gap=1)

    assert len(pens) == 2
    assert pens[0].direction == "up"
    assert pens[0].macd_area >= 0


def test_center_extension_keeps_range_fixed():
    f = [_fr("bottom", 30, 100, 0), _fr("top", 31, 120, 1), _fr("bottom", 32, 105, 2), _fr("top", 33, 118, 3)]
    pens = [
        _pen(f[0], f[1], "up", 100, 120),
        _pen(f[1], f[2], "down", 105, 120),
        _pen(f[2], f[3], "up", 105, 118),
        _pen(f[3], _fr("bottom", 34, 106, 4), "down", 106, 118),
    ]

    centers, init_zd, init_zg = build_centers_with_invariants(pens)

    assert len(centers) == 1
    assert centers[0].pen_count == 4
    assert centers[0].zd == init_zd[0] == 105
    assert centers[0].zg == init_zg[0] == 118


def test_bullish_divergence_requires_lower_low_and_power_decay():
    prev = _pen(_fr("top", 30, 120, 0), _fr("bottom", 31, 100, 1), "down", 100, 120, area=100)
    cur = _pen(_fr("top", 32, 118, 2), _fr("bottom", 33, 98, 3), "down", 98, 118, area=60)

    assert has_bullish_divergence(prev, cur, ratio=0.8)


def test_macd_histogram_uses_adjust_false_and_pen_power():
    idx = pd.date_range("2024-01-02T14:30:00+00:00", periods=40, freq="min")
    close = pd.Series(range(40), index=idx, dtype=float)
    hist = macd_histogram(close)
    pen = _pen(_fr("bottom", 35, 100, 0), _fr("top", 39, 110, 1), "up", 100, 110)

    assert pen_power(hist, pen) == pytest.approx(hist.loc[pen.start.pivot_ts : pen.end.pivot_ts].abs().sum())
