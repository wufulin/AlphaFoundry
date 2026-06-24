from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

from chanback.chanlun.types import Center, Confirmable, Fractal, Pen

SignalKind = Literal["second_buy", "third_buy", "divergence_exit"]


@dataclass(frozen=True)
class Signal:
    kind: SignalKind
    ts: pd.Timestamp
    price_level: float
    stop_level: float
    reason: str
    evidence: tuple[Confirmable, ...]
    source: str = "strategy"


def make_signal(
    kind: SignalKind,
    ts: pd.Timestamp,
    price_level: float,
    stop_level: float,
    reason: str,
    evidence: tuple[Confirmable, ...],
    source: str = "strategy",
) -> Signal:
    if source == "strategy" and not evidence:
        raise ValueError(f"strategy signal ({kind}) must carry non-empty evidence for audit")
    return Signal(kind, pd.Timestamp(ts), float(price_level), float(stop_level), reason, tuple(evidence), source)


def detect_third_buy(center: Center, breakout_pen: Pen, pullback_fractal: Fractal, confirmation_pen: Pen, tolerance_bps: int, ts: pd.Timestamp) -> Signal | None:
    if breakout_pen.end.price <= center.zg:
        return None
    if pullback_fractal.price < center.zg * (1 - tolerance_bps / 10000):
        return None
    if confirmation_pen.direction != "up":
        return None
    if not (breakout_pen.end.pivot_ts < pullback_fractal.pivot_ts):
        return None
    if not (pullback_fractal.confirm_ts <= confirmation_pen.end_confirm_ts <= pd.Timestamp(ts)):
        return None
    return make_signal("third_buy", ts, center.zg, pullback_fractal.price, "breakout above zg + pullback held + 1m up-pen confirmed", (center, breakout_pen, pullback_fractal, confirmation_pen))


def detect_second_buy(
    center: Center | None,
    regime: str,
    prev_down_pen: Pen,
    curr_down_pen: Pen,
    bottom_fractal: Fractal,
    confirmation_pen: Pen,
    ratio: float,
    ts: pd.Timestamp,
) -> Signal | None:
    if regime not in ("uptrend", "range"):
        return None
    if not (curr_down_pen.low < prev_down_pen.low):
        return None
    if not (curr_down_pen.macd_area < prev_down_pen.macd_area * ratio):
        return None
    if bottom_fractal.kind != "bottom":
        return None
    if confirmation_pen.direction != "up" or confirmation_pen.end_confirm_ts > pd.Timestamp(ts):
        return None
    evidence = tuple(x for x in (center, prev_down_pen, curr_down_pen, bottom_fractal, confirmation_pen) if x is not None)
    return make_signal("second_buy", ts, bottom_fractal.price, bottom_fractal.price, f"bullish divergence in {regime}", evidence)


def detect_divergence_exit(prev_up_pen: Pen, curr_up_pen: Pen, ratio: float, ts: pd.Timestamp) -> Signal | None:
    if not (curr_up_pen.high > prev_up_pen.high):
        return None
    if not (curr_up_pen.macd_area < prev_up_pen.macd_area * ratio):
        return None
    if curr_up_pen.end_confirm_ts > pd.Timestamp(ts):
        return None
    return make_signal("divergence_exit", ts, curr_up_pen.high, curr_up_pen.high, "bearish divergence at new high", (prev_up_pen, curr_up_pen))


def generate_signals(view, bars_1m: pd.DataFrame, config: dict) -> tuple[list[Signal], list[Signal]]:
    cl = config.get("chanlun", config)
    tol = int(cl.get("tolerance_bps", 5))
    ratio = float(cl.get("divergence_ratio", 0.8))
    entries: list[Signal] = []
    exits: list[Signal] = []
    for _, bar in bars_1m.sort_values("ts").iterrows():
        ts = pd.Timestamp(bar["ts"])
        close = float(bar["close"])
        snap = view.visible_at(ts)
        sig = _try_third_buy(snap, ts, close, tol)
        if sig is None:
            sig = _try_second_buy(snap, ts, close, ratio)
        if sig is not None and (not entries or entries[-1].ts != sig.ts):
            entries.append(sig)
        exit_sig = _try_divergence_exit(snap, ts, ratio)
        if exit_sig is not None:
            exits.append(exit_sig)
    return entries, exits


def _try_third_buy(snap, ts: pd.Timestamp, close: float, tol: int) -> Signal | None:
    if _regime_from_snap(snap, close) != "uptrend":
        return None
    c5 = snap.tf5m.latest_center
    if c5 is None:
        return None
    # 用 index 反向扫 O(k)，不建全 list / 不切片复制
    breakout = snap.tf5m.latest_pen_where("up", lambda p: p.end.price > c5.zg)
    pullback = snap.tf1m.latest_fractal("bottom")
    confirm = snap.tf1m.latest_pen("up")
    if breakout is None or pullback is None or confirm is None:
        return None
    # entry 只在向上确认笔确认的当根 bar 生成一次（事件驱动，避免每 bar 重复 + 退出后立刻重入）
    if confirm.end_confirm_ts != ts:
        return None
    return detect_third_buy(c5, breakout, pullback, confirm, tol, ts)


def _try_second_buy(snap, ts: pd.Timestamp, close: float, ratio: float) -> Signal | None:
    regime = _regime_from_snap(snap, close)
    down = snap.tf1m.latest_n_pens("down", 2)   # 最近 2 根 down pen（新→旧），O(k)
    if len(down) < 2:
        return None
    bottom = snap.tf1m.latest_fractal("bottom")
    confirm = snap.tf1m.latest_pen("up")
    if bottom is None or confirm is None:
        return None
    if confirm.end_confirm_ts != ts:
        return None
    curr_down, prev_down = down[0], down[1]   # down[0]=最新（curr，创新低），down[1]=次新（prev）
    return detect_second_buy(snap.tf5m.latest_center, regime, prev_down, curr_down, bottom, confirm, ratio, ts)


def _try_divergence_exit(snap, ts: pd.Timestamp, ratio: float) -> Signal | None:
    up = snap.tf1m.latest_n_pens("up", 2)
    if len(up) < 2:
        return None
    curr_up, prev_up = up[0], up[1]
    # 只在 curr up pen 确认的当根 bar 生成一次；否则同一对笔在后续每 bar 重复触发（实测 87% 重复）
    if curr_up.end_confirm_ts != ts:
        return None
    return detect_divergence_exit(prev_up, curr_up, ratio, ts)


def _regime_from_snap(snap, close: float) -> str:
    c = snap.tf15m.latest_center
    if c is None:
        return "unknown"
    if c.zd <= close <= c.zg:
        return "range"
    return "uptrend" if close > c.zg else "downtrend"
