from __future__ import annotations

from pathlib import Path
from typing import Protocol

import pandas as pd

from chanback.data.schema import normalize_bars


class Provider(Protocol):
    def fetch_bars(self, symbol: str, start: str | None, end: str | None) -> pd.DataFrame: ...


class CsvProvider:
    def __init__(self, input_path: Path):
        self.input_path = Path(input_path)

    def fetch_bars(self, symbol: str, start: str | None, end: str | None) -> pd.DataFrame:
        df = pd.read_parquet(self.input_path) if self.input_path.suffix == ".parquet" else pd.read_csv(self.input_path, parse_dates=["ts"])
        df = df[df["symbol"] == symbol]
        ts = pd.to_datetime(df["ts"], utc=True)
        if start is not None:
            df = df[ts >= _utc_timestamp(start)]
        if end is not None:
            df = df[pd.to_datetime(df["ts"], utc=True) <= _utc_timestamp(end)]
        return _normalize(df)


class AlpacaProvider:
    def __init__(self, key_id: str, secret_key: str, timeframe: str = "1Min", adjustment: str = "split"):
        from alpaca.data.historical import StockHistoricalDataClient

        self.client = StockHistoricalDataClient(key_id, secret_key)
        self.timeframe = timeframe
        self.adjustment = adjustment

    def fetch_bars(self, symbol: str, start: str | None, end: str | None) -> pd.DataFrame:
        if start is None or end is None:
            raise ValueError("AlpacaProvider requires start and end")
        from alpaca.data.requests import StockBarsRequest

        req = StockBarsRequest(
            symbol_or_symbols=symbol,
            timeframe=_alpaca_timeframe(self.timeframe),
            start=pd.Timestamp(start),
            end=pd.Timestamp(end),
            adjustment=self.adjustment,
        )
        raw = self.client.get_stock_bars(req).df.reset_index()
        return _normalize(raw.rename(columns={"timestamp": "ts"}))


class PolygonProvider:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def fetch_bars(self, symbol: str, start: str | None, end: str | None) -> pd.DataFrame:
        if start is None or end is None:
            raise ValueError("PolygonProvider requires start and end")
        import requests

        url = f"https://api.polygon.io/v2/aggs/ticker/{symbol}/range/1/minute/{start}/{end}"
        params = {"adjusted": "true", "sort": "asc", "limit": 50000, "apiKey": self.api_key}
        rows = []
        while url:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            payload = resp.json()
            rows.extend(payload.get("results", []))
            url = payload.get("next_url")
            params = {"apiKey": self.api_key} if url else None
        raw = pd.DataFrame(rows).rename(columns={"t": "ts", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
        if raw.empty:
            return _normalize(pd.DataFrame(columns=["symbol", "ts", "open", "high", "low", "close", "volume"]))
        raw["symbol"] = symbol
        raw["ts"] = pd.to_datetime(raw["ts"], unit="ms", utc=True)
        return _normalize(raw)


def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    out = normalize_bars(df)
    out["source"] = "provider"
    out["adjusted"] = pd.Series([True] * len(out), dtype=object)
    return out


def _utc_timestamp(value: str) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def _alpaca_timeframe(value: str):
    from alpaca.data.timeframe import TimeFrame

    normalized = value.lower()
    if normalized in {"1min", "1minute", "minute"}:
        return TimeFrame.Minute
    if normalized in {"1d", "1day", "day"}:
        return TimeFrame.Day
    raise ValueError(f"unsupported Alpaca timeframe: {value}")
