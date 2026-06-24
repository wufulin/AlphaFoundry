from __future__ import annotations

import pandas as pd


def macd_histogram(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    signal_line = macd.ewm(span=signal, adjust=False).mean()
    return macd - signal_line


def pen_power(hist: pd.Series, pen) -> float:
    seg = hist.loc[pen.start.pivot_ts : pen.end.pivot_ts]
    return float(seg.abs().sum())
