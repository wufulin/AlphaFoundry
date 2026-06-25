"""第二阶段：日线级别缠论信号。

单周期（日线）：日线 fractal/pen/center + 二买/三买入场 + 顶背驰退出。
day_view 是 `TimeframeStructures`（日线），visible(ts) 返回 `VisibleTF`（复用 multiface 的 latest_* O(k) 查询）。
detect_* 直接复用 strategy.chanlun_strategy（周期无关），保持事件驱动 dedupe（信号在对应结构确认当根 bar 生成一次）。
"""
from __future__ import annotations

import pandas as pd

from chanback.strategy.chanlun_strategy import (
    detect_divergence_exit,
    detect_second_buy,
    detect_third_buy,
    Signal,
)


def _regime(latest_center, close: float) -> str:
    """单周期日线 regime：close vs 日线中枢。"""
    if latest_center is None:
        return "unknown"
    c = latest_center
    if c.zd <= close <= c.zg:
        return "range"
    return "uptrend" if close > c.zg else "downtrend"


def generate_daily_signals(day_view, bars_1d: pd.DataFrame, config: dict) -> tuple[list[Signal], list[Signal]]:
    cl = config["chanlun"]
    tol = int(cl.get("tolerance_bps", 5))
    ratio = float(cl.get("divergence_ratio", 0.8))
    entries: list[Signal] = []
    exits: list[Signal] = []
    for _, bar in bars_1d.sort_values("ts").iterrows():
        ts = pd.Timestamp(bar["ts"])
        close = float(bar["close"])
        snap = day_view.visible(ts)
        regime = _regime(snap.latest_center, close)
        sig = _try_third_buy(snap, ts, close, tol, regime)
        if sig is None:
            sig = _try_second_buy(snap, ts, ratio, regime)
        if sig is not None and (not entries or entries[-1].ts != sig.ts):
            entries.append(sig)
        exit_sig = _try_divergence_exit(snap, ts, ratio)
        if exit_sig is not None:
            exits.append(exit_sig)
    return entries, exits


def _try_third_buy(snap, ts, close, tol, regime) -> Signal | None:
    if regime != "uptrend":
        return None
    c = snap.latest_center
    if c is None:
        return None
    confirm = snap.latest_pen("up")
    if confirm is None or confirm.end_confirm_ts != ts:  # 向上确认笔确认当根（事件驱动 dedupe）
        return None
    # 缠论三买时序反推：confirm(向上确认笔) → pullback(其起点处的回抽底分型) → breakout(更前的突破笔 end>zg)。
    # 各自取 latest 会失败：latest_pen_where(end>zg) 常与 latest_pen(up) 同笔，无"突破→回抽"可言。
    pullback = next((f for f in reversed(snap.fractals) if f.kind == "bottom" and f.pivot_ts <= confirm.start.pivot_ts), None)
    if pullback is None:
        return None
    breakout = next((p for p in reversed(snap.pens) if p.direction == "up" and p.end.pivot_ts < pullback.pivot_ts and p.end.price > c.zg), None)
    if breakout is None:
        return None
    return detect_third_buy(c, breakout, pullback, confirm, tol, ts)


def _try_second_buy(snap, ts, ratio, regime) -> Signal | None:
    if regime not in ("uptrend", "range"):
        return None
    down = snap.latest_n_pens("down", 2)
    if len(down) < 2:
        return None
    bottom = snap.latest_fractal("bottom")
    confirm = snap.latest_pen("up")
    if bottom is None or confirm is None:
        return None
    if confirm.end_confirm_ts != ts:
        return None
    curr_down, prev_down = down[0], down[1]  # 新→旧
    return detect_second_buy(snap.latest_center, regime, prev_down, curr_down, bottom, confirm, ratio, ts)


def _try_divergence_exit(snap, ts, ratio) -> Signal | None:
    up = snap.latest_n_pens("up", 2)
    if len(up) < 2:
        return None
    curr_up, prev_up = up[0], up[1]
    if curr_up.end_confirm_ts != ts:
        return None
    return detect_divergence_exit(prev_up, curr_up, ratio, ts)
