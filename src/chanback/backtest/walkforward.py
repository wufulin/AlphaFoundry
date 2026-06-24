from __future__ import annotations

import numpy as np
import pandas as pd

from chanback.backtest.monkey import _run

NY = "America/New_York"


def _generate_windows(start: pd.Timestamp, end: pd.Timestamp, test_months: int, step_months: int) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    windows: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    cur = pd.Timestamp(start)
    end = pd.Timestamp(end)
    while cur < end:
        w_end = min(cur + pd.DateOffset(months=test_months), end)
        windows.append((cur, w_end))
        cur = cur + pd.DateOffset(months=step_months)
    return windows


def walk_forward(bars: pd.DataFrame, entries: list, exits: list, config: dict, test_months: int = 3, step_months: int = 3, min_bars_per_window: int = 100) -> list[dict]:
    work = bars.sort_values("ts").reset_index(drop=True).copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    start = pd.Timestamp(work["ts"].iloc[0]).tz_convert(NY)
    end = pd.Timestamp(work["ts"].iloc[-1]).tz_convert(NY)
    results: list[dict] = []
    for w_start, w_end in _generate_windows(start, end, test_months, step_months):
        mask = (work["ts"] >= w_start) & (work["ts"] < w_end)
        w_bars = work.loc[mask]
        if len(w_bars) < min_bars_per_window:
            continue
        w_entries = [s for s in entries if w_start <= pd.Timestamp(s.ts) < w_end]
        w_exits = [s for s in exits if w_start <= pd.Timestamp(s.ts) < w_end]
        _, metrics = _run(w_bars, w_entries, w_exits, config)
        metrics["window_start"] = str(w_start)
        metrics["window_end"] = str(w_end)
        metrics["window_trade_count"] = len(w_entries)
        results.append(metrics)
    return results


def summarize_walk_forward(window_metrics: list[dict], positive_window_threshold: float = 0.6) -> dict:
    if not window_metrics:
        return {"n_windows": 0, "return_consistency": "fail", "reason": "no valid windows"}
    returns = [m["total_return"] for m in window_metrics]
    sharpes = [m["sharpe"] for m in window_metrics]
    dds = [m["max_drawdown"] for m in window_metrics]
    pos_pct = float(np.mean([r > 0 for r in returns]))
    return {
        "n_windows": len(window_metrics),
        "positive_return_windows": int(np.sum([r > 0 for r in returns])),
        "positive_return_pct": pos_pct,
        "median_return": float(np.median(returns)),
        "worst_window_return": float(np.min(returns)),
        "best_window_return": float(np.max(returns)),
        "median_sharpe": float(np.median(sharpes)),
        "worst_window_drawdown": float(np.min(dds)),
        "median_trade_count": float(np.median([m["window_trade_count"] for m in window_metrics])),
        "return_consistency": "pass" if pos_pct >= positive_window_threshold else "fail",
    }
