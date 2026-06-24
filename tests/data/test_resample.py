import pandas as pd

from chanback.data.calendar import filter_regular_hours
from chanback.data.resample import resample_ohlcv


def test_resample_5m_ohlcv_and_bar_close_ts():
    ts = pd.date_range("2024-01-02T14:30:00+00:00", periods=5, freq="min")
    bars = pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": ts,
            "open": [100, 101, 102, 103, 104],
            "high": [101, 103, 104, 106, 105],
            "low": [99, 100, 101, 102, 103],
            "close": [100.5, 102, 103, 104, 104.5],
            "volume": [10, 20, 30, 40, 50],
        }
    )

    out = resample_ohlcv(bars, "5min", closed="left", label="left")

    assert len(out) == 1
    row = out.iloc[0]
    assert row["open"] == 100
    assert row["high"] == 106
    assert row["low"] == 99
    assert row["close"] == 104.5
    assert row["volume"] == 150
    assert row["bar_close_ts"] == pd.Timestamp("2024-01-02T14:35:00+00:00")


def test_resample_does_not_mix_trading_days():
    bars = pd.DataFrame(
        {
            "symbol": ["TSLA", "TSLA"],
            "ts": [
                pd.Timestamp("2024-01-02T20:59:00+00:00"),
                pd.Timestamp("2024-01-03T14:30:00+00:00"),
            ],
            "open": [100, 200],
            "high": [101, 201],
            "low": [99, 199],
            "close": [100, 200],
            "volume": [1, 1],
        }
    )

    out = resample_ohlcv(bars, "5min")

    assert len(out) == 2
    assert list(out["open"]) == [100, 200]


def test_filter_regular_hours_truncates_half_day():
    bars = pd.DataFrame(
        {
            "symbol": ["TSLA", "TSLA"],
            "ts": [
                pd.Timestamp("2024-11-29T17:59:00+00:00"),
                pd.Timestamp("2024-11-29T18:01:00+00:00"),
            ],
            "open": [1, 2],
            "high": [1, 2],
            "low": [1, 2],
            "close": [1, 2],
            "volume": [1, 1],
        }
    )

    out = filter_regular_hours(bars, calendar_name="XNYS")

    assert len(out) == 1
    assert out.iloc[0]["ts"] == pd.Timestamp("2024-11-29T17:59:00+00:00")
