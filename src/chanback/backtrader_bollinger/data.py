from __future__ import annotations

import os
from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd
import exchange_calendars as xcals

from chanback.backtrader_bollinger.config import DataConfig
from chanback.data.calendar import filter_regular_hours
from chanback.data.providers import AlpacaProvider, CsvProvider
from chanback.data.resample import resample_daily, resample_ohlcv
from chanback.data.schema import BAR_COLUMNS, normalize_bars


@dataclass(frozen=True)
class DataQuality:
    symbol: str
    start: str
    end: str
    bar_count: int
    duplicate_timestamps: int
    null_ohlcv_cells: int
    missing_trading_days: int
    rth_only: bool
    input_timeframe: str
    target_timeframe: str

    def to_dict(self) -> dict:
        return asdict(self)


def load_or_fetch_bars(
    input_path: Path | None,
    cache_path: Path | None,
    symbol: str,
    start: str | None,
    end: str | None,
    data_config: DataConfig,
) -> tuple[pd.DataFrame, dict]:
    if input_path is not None:
        bars = CsvProvider(Path(input_path)).fetch_bars(symbol, start, end)
        return bars, _metadata("alpaca-cache", input_path, symbol, start, end, data_config)

    if data_config.provider != "alpaca":
        raise ValueError(f"unsupported provider for bollinger backtest: {data_config.provider}")
    key_id = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key_id or not secret:
        raise ValueError("Alpaca credentials missing: set APCA_API_KEY_ID and APCA_API_SECRET_KEY")

    provider = AlpacaProvider(key_id, secret, timeframe=data_config.input_timeframe, adjustment=data_config.adjustment)
    bars = provider.fetch_bars(symbol, start, end)
    if cache_path is not None:
        Path(cache_path).parent.mkdir(parents=True, exist_ok=True)
        bars.to_parquet(cache_path)
    return bars, _metadata("alpaca-api", cache_path, symbol, start, end, data_config)


def prepare_backtrader_bars(raw: pd.DataFrame, symbol: str, data_config: DataConfig) -> tuple[pd.DataFrame, DataQuality]:
    raw_symbol = raw[raw["symbol"] == symbol].copy() if "symbol" in raw else raw.copy()
    duplicate_timestamps = int(raw_symbol.duplicated(["symbol", "ts"]).sum()) if {"symbol", "ts"}.issubset(raw_symbol.columns) else 0

    bars = normalize_bars(raw_symbol, BAR_COLUMNS)
    if data_config.rth_only and _is_intraday(data_config.input_timeframe):
        bars = filter_regular_hours(bars)

    if _is_daily(data_config.target_timeframe):
        prepared = bars.copy() if _is_daily(data_config.input_timeframe) else resample_daily(bars)
        if "bar_close_ts" not in prepared:
            prepared["bar_close_ts"] = pd.to_datetime(prepared["ts"], utc=True) + pd.Timedelta(days=1)
    else:
        prepared = resample_ohlcv(bars, data_config.target_timeframe)

    prepared = _ordered_bars(prepared)
    quality = _quality(prepared, symbol, duplicate_timestamps, data_config)
    return prepared, quality


def _metadata(
    data_source: str,
    path: Path | None,
    symbol: str,
    start: str | None,
    end: str | None,
    data_config: DataConfig,
) -> dict:
    return {
        "data_source": data_source,
        "cache_path": str(path) if path is not None else "",
        "symbol": symbol,
        "start": start,
        "end": end,
        "input_timeframe": data_config.input_timeframe,
        "target_timeframe": data_config.target_timeframe,
        "adjustment": data_config.adjustment,
        "rth_only": data_config.rth_only,
        "extended_hours": data_config.extended_hours,
    }


def _ordered_bars(df: pd.DataFrame) -> pd.DataFrame:
    columns = ["symbol", "ts", "open", "high", "low", "close", "volume"]
    extras = [col for col in df.columns if col not in columns]
    return df.loc[:, columns + extras].sort_values(["symbol", "ts"]).reset_index(drop=True)


def _quality(df: pd.DataFrame, symbol: str, duplicate_timestamps: int, data_config: DataConfig) -> DataQuality:
    null_ohlcv = int(df[["open", "high", "low", "close", "volume"]].isna().sum().sum()) if len(df) else 0
    ts = pd.to_datetime(df["ts"], utc=True) if len(df) else pd.Series(dtype="datetime64[ns, UTC]")
    return DataQuality(
        symbol=symbol,
        start=str(ts.min()) if len(ts) else "",
        end=str(ts.max()) if len(ts) else "",
        bar_count=int(len(df)),
        duplicate_timestamps=duplicate_timestamps,
        null_ohlcv_cells=null_ohlcv,
        missing_trading_days=_missing_trading_days(df),
        rth_only=data_config.rth_only,
        input_timeframe=data_config.input_timeframe,
        target_timeframe=data_config.target_timeframe,
    )


def _is_daily(timeframe: str) -> bool:
    return timeframe.lower() in {"1d", "1day", "day", "daily"}


def _is_intraday(timeframe: str) -> bool:
    return not _is_daily(timeframe)


def _missing_trading_days(df: pd.DataFrame) -> int:
    if df.empty:
        return 0
    ts = pd.to_datetime(df["ts"], utc=True)
    start = ts.min().date().isoformat()
    end = ts.max().date().isoformat()
    calendar = xcals.get_calendar("XNYS")
    expected = calendar.sessions_in_range(start, end)
    if "trading_date" in df:
        observed = set(pd.to_datetime(df["trading_date"]).dt.date)
    else:
        observed = set(ts.dt.tz_convert("America/New_York").dt.date)
    expected_dates = {session.date() for session in expected}
    return len(expected_dates - observed)
