from __future__ import annotations

import re

import pandas as pd


def _timeframe_delta(timeframe: str) -> pd.Timedelta:
    match = re.fullmatch(r"(\d+)\s*(min|minute|minutes|h|hour|hours)", timeframe)
    if not match:
        return pd.Timedelta(timeframe)
    value = int(match.group(1))
    unit = match.group(2)
    if unit.startswith("min"):
        return pd.Timedelta(minutes=value)
    return pd.Timedelta(hours=value)


def resample_ohlcv(
    df: pd.DataFrame,
    timeframe: str,
    closed: str = "left",
    label: str = "left",
) -> pd.DataFrame:
    if df.empty:
        out = df.copy()
        out["bar_close_ts"] = pd.Series(dtype="datetime64[ns, UTC]")
        return out

    work = df.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    work["trading_date"] = work["ts"].dt.tz_convert("America/New_York").dt.date
    work = work.sort_values(["symbol", "ts"]).set_index("ts")

    parts: list[pd.DataFrame] = []
    for (symbol, trading_date), group in work.groupby(["symbol", "trading_date"], sort=True):
        agg = group.resample(timeframe, closed=closed, label=label).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
        )
        agg = agg.dropna(subset=["open", "high", "low", "close"]).reset_index()
        if agg.empty:
            continue
        agg["symbol"] = symbol
        agg["trading_date"] = trading_date
        parts.append(agg)

    if not parts:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume", "symbol", "trading_date", "bar_close_ts"])
    out = pd.concat(parts, ignore_index=True)
    out["bar_close_ts"] = pd.to_datetime(out["ts"], utc=True) + _timeframe_delta(timeframe)
    return out.sort_values(["symbol", "ts"]).reset_index(drop=True)
