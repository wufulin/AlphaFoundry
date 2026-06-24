import pandas as pd

from chanback.chanlun.fractal import detect_fractals
from chanback.chanlun.merge import merge_inclusions


def _bars(highs, lows):
    ts = pd.date_range("2024-01-02T14:30:00+00:00", periods=len(highs), freq="min")
    return pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": ts,
            "open": highs,
            "high": highs,
            "low": lows,
            "close": lows,
            "volume": 1,
        }
    )


def test_merge_records_multilevel_inclusion_sources():
    bars = _bars([10, 9, 8, 12], [1, 2, 3, 0])

    merged = merge_inclusions(bars)

    assert len(merged) == 2
    assert merged.iloc[0]["merged_from"] == (0, 1, 2)
    assert merged.iloc[0]["direction_source"] == "default"


def test_detect_fractals_separates_pivot_and_confirm_ts():
    bars = _bars([10, 15, 11, 9], [5, 6, 4, 3])
    fractals = detect_fractals(bars)

    assert fractals[0].kind == "top"
    assert fractals[0].pivot_ts == pd.Timestamp("2024-01-02T14:31:00+00:00")
    assert fractals[0].confirm_ts == pd.Timestamp("2024-01-02T14:32:00+00:00")


def test_equal_high_low_boundary_skips_fractal():
    bars = _bars([10, 10, 10], [5, 5, 5])

    assert detect_fractals(bars) == []
