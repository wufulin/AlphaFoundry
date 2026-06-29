from pathlib import Path
import sys
import types

import pandas as pd

from chanback.backtrader_bollinger.config import DataConfig
from chanback.backtrader_bollinger.data import (
    DataQuality,
    load_or_fetch_bars,
    prepare_backtrader_bars,
)
from chanback.data.providers import AlpacaProvider


def _install_fake_alpaca(monkeypatch):
    historical = types.ModuleType("alpaca.data.historical")

    class FakeStockHistoricalDataClient:
        def __init__(self, key_id: str, secret_key: str):
            self.key_id = key_id
            self.secret_key = secret_key

    historical.StockHistoricalDataClient = FakeStockHistoricalDataClient
    monkeypatch.setitem(sys.modules, "alpaca", types.ModuleType("alpaca"))
    monkeypatch.setitem(sys.modules, "alpaca.data", types.ModuleType("alpaca.data"))
    monkeypatch.setitem(sys.modules, "alpaca.data.historical", historical)


def _minute_rows() -> pd.DataFrame:
    ts = pd.to_datetime(
        [
            "2020-01-02T13:00:00Z",
            "2020-01-02T14:30:00Z",
            "2020-01-02T14:31:00Z",
            "2020-01-02T21:00:00Z",
            "2020-01-03T14:30:00Z",
            "2020-01-03T14:31:00Z",
        ],
        utc=True,
    )
    return pd.DataFrame(
        {
            "symbol": ["TSLA"] * len(ts),
            "ts": ts,
            "open": [99, 100, 101, 999, 102, 103],
            "high": [100, 102, 103, 1000, 104, 105],
            "low": [98, 99, 100, 998, 101, 102],
            "close": [99, 101, 102, 999, 103, 104],
            "volume": [10, 100, 200, 9999, 300, 400],
        }
    )


def _data_config() -> DataConfig:
    return DataConfig(
        provider="alpaca",
        input_timeframe="1Min",
        target_timeframe="1D",
        rth_only=True,
        adjustment="split",
        extended_hours=False,
    )


def test_alpaca_provider_keeps_existing_defaults(monkeypatch):
    _install_fake_alpaca(monkeypatch)

    provider = AlpacaProvider("key", "secret")

    assert provider.timeframe == "1Min"
    assert provider.adjustment == "split"


def test_prepare_backtrader_bars_filters_rth_and_resamples_daily():
    bars, quality = prepare_backtrader_bars(_minute_rows(), "TSLA", _data_config())

    assert list(bars.columns)[:6] == ["symbol", "ts", "open", "high", "low", "close"]
    assert len(bars) == 2
    assert bars.iloc[0]["open"] == 100
    assert bars.iloc[0]["close"] == 102
    assert bars.iloc[0]["volume"] == 300
    assert isinstance(quality, DataQuality)
    assert quality.symbol == "TSLA"
    assert quality.rth_only is True
    assert quality.duplicate_timestamps == 0
    assert quality.missing_trading_days == 0


def test_load_or_fetch_reads_cache_without_network(tmp_path: Path):
    src = tmp_path / "bars.parquet"
    _minute_rows().to_parquet(src)

    bars, metadata = load_or_fetch_bars(
        input_path=src,
        cache_path=None,
        symbol="TSLA",
        start=None,
        end=None,
        data_config=_data_config(),
    )

    assert len(bars) == len(_minute_rows())
    assert metadata["data_source"] == "alpaca-cache"
    assert metadata["cache_path"] == str(src)
    assert metadata["adjustment"] == "split"
