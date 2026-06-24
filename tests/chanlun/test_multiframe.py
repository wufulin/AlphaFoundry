import pandas as pd

from chanback.chanlun.multiframe import build_multiframe_view, latest_center, regime_at


def _make_bars(closes, tf_minutes, start="2024-01-02T14:30:00+00:00"):
    ts = pd.date_range(start, periods=len(closes), freq=f"{tf_minutes}min")
    return pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": ts,
            "open": closes,
            "high": [c + 1 for c in closes],
            "low": [c - 1 for c in closes],
            "close": closes,
            "volume": 1000,
            "bar_close_ts": ts + pd.Timedelta(minutes=tf_minutes),
        }
    )


def test_5m_structure_not_visible_before_bar_close():
    bars_1m = _make_bars([10, 11, 9, 12, 8, 13], 1).drop(columns=["bar_close_ts"])
    bars_5m = _make_bars([10, 13, 9, 14, 8, 15], 5)

    view = build_multiframe_view(bars_1m, bars_5m, bars_5m, {"min_merged_bars_between_fractals": 1})

    assert len(view.visible_at(pd.Timestamp("2024-01-02T14:34:00+00:00")).tf5m.fractals) == 0
    assert len(view.visible_at(pd.Timestamp("2024-01-02T14:45:00+00:00")).tf5m.fractals) >= 1


def test_visible_at_is_monotonic():
    bars = _make_bars([10, 13, 11, 14, 12, 15, 13, 16], 1).drop(columns=["bar_close_ts"])
    view = build_multiframe_view(bars, bars, bars, {"min_merged_bars_between_fractals": 1})
    counts = [len(view.visible_at(bars["ts"].iloc[i]).tf1m.fractals) for i in range(len(bars))]

    assert counts == sorted(counts)


def test_latest_center_returns_none_when_empty():
    bars = _make_bars([10, 11], 1).drop(columns=["bar_close_ts"])
    view = build_multiframe_view(bars, bars, bars, {"min_merged_bars_between_fractals": 1})

    assert latest_center(view, "5m", pd.Timestamp("2024-01-02T14:35:00+00:00")) is None


def test_regime_unknown_without_center():
    bars = _make_bars([10, 11], 1).drop(columns=["bar_close_ts"])
    view = build_multiframe_view(bars, bars, bars, {"min_merged_bars_between_fractals": 1})

    assert regime_at(view, pd.Timestamp("2024-01-02T14:31:00+00:00"), 10.5) == "unknown"
