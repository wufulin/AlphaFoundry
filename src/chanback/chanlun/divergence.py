from __future__ import annotations

from chanback.chanlun.types import Pen


def has_bullish_divergence(prev: Pen, cur: Pen, ratio: float) -> bool:
    return cur.low < prev.low and cur.macd_area < prev.macd_area * ratio


def has_bearish_divergence(prev: Pen, cur: Pen, ratio: float) -> bool:
    return cur.high > prev.high and cur.macd_area < prev.macd_area * ratio
