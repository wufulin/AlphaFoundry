from __future__ import annotations

import pandas as pd


def _contains(a: dict, b: dict) -> bool:
    return a["high"] >= b["high"] and a["low"] <= b["low"]


def _merge_pair(a: dict, b: dict, direction: str) -> dict:
    if direction == "down":
        high = min(float(a["high"]), float(b["high"]))
        low = min(float(a["low"]), float(b["low"]))
    else:
        high = max(float(a["high"]), float(b["high"]))
        low = max(float(a["low"]), float(b["low"]))
    out = dict(a)
    out["high"] = high
    out["low"] = low
    out["open"] = a["open"]
    out["close"] = b["close"]
    out["volume"] = float(a.get("volume", 0)) + float(b.get("volume", 0))
    out["merged_from"] = tuple(a.get("merged_from", ())) + tuple(b.get("merged_from", ()))
    out["direction_source"] = a.get("direction_source", "default")
    if "bar_close_ts" in b:
        out["bar_close_ts"] = b["bar_close_ts"]
    return out


def _infer_direction(prev: dict, cur: dict, fallback: str) -> tuple[str, str]:
    if cur["high"] > prev["high"] and cur["low"] > prev["low"]:
        return "up", "bars"
    if cur["high"] < prev["high"] and cur["low"] < prev["low"]:
        return "down", "bars"
    return fallback, "default" if fallback == "up" else "carry"


def merge_inclusions(bars: pd.DataFrame) -> pd.DataFrame:
    if bars.empty:
        return bars.copy()
    records = []
    for idx, row in bars.sort_values("ts").reset_index(drop=True).iterrows():
        rec = row.to_dict()
        rec["merged_from"] = (idx,)
        rec["direction_source"] = "default"
        records.append(rec)

    merged: list[dict] = []
    direction = "up"
    source = "default"
    for rec in records:
        if len(merged) >= 1:
            direction, source = _infer_direction(merged[-1], rec, direction)
        rec["direction_source"] = source
        merged.append(rec)
        while len(merged) >= 2 and _contains(merged[-2], merged[-1]):
            last = merged.pop()
            prev = merged.pop()
            combined = _merge_pair(prev, last, direction)
            combined["direction_source"] = source if source != "carry" else prev.get("direction_source", "default")
            merged.append(combined)
            if len(merged) >= 2:
                direction, source = _infer_direction(merged[-2], merged[-1], direction)
    return pd.DataFrame(merged).reset_index(drop=True)
