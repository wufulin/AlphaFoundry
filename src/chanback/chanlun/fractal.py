from __future__ import annotations

import pandas as pd

from chanback.chanlun.types import Fractal


def detect_fractals(bars: pd.DataFrame, bar_close_ts_map: dict[pd.Timestamp, pd.Timestamp] | None = None) -> list[Fractal]:
    if len(bars) < 3:
        return []
    work = bars.sort_values("ts").reset_index(drop=True)
    close_map = bar_close_ts_map or {}
    fractals: list[Fractal] = []
    for i in range(1, len(work) - 1):
        prev = work.iloc[i - 1]
        mid = work.iloc[i]
        nxt = work.iloc[i + 1]
        if (
            mid["high"] == prev["high"]
            or mid["high"] == nxt["high"]
            or mid["low"] == prev["low"]
            or mid["low"] == nxt["low"]
        ):
            continue
        kind = None
        price = None
        if mid["high"] > prev["high"] and mid["high"] > nxt["high"]:
            kind = "top"
            price = float(mid["high"])
        elif mid["low"] < prev["low"] and mid["low"] < nxt["low"]:
            kind = "bottom"
            price = float(mid["low"])
        if kind is None:
            continue
        right_ts = pd.Timestamp(nxt["ts"])
        confirm_ts = pd.Timestamp(close_map.get(right_ts, right_ts))
        pivot_ts = pd.Timestamp(mid["ts"])
        bar_close_ts = pd.Timestamp(close_map[right_ts]) if right_ts in close_map else None
        merged_from = tuple(mid.get("merged_from", (int(i),)))
        fractals.append(Fractal(kind, pivot_ts, confirm_ts, price, int(i), bar_close_ts, merged_from))
    return fractals
