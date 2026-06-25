from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Iterator, Literal

import pandas as pd

from chanback.chanlun.center import build_centers_with_invariants
from chanback.chanlun.fractal import detect_fractals
from chanback.chanlun.merge import merge_inclusions
from chanback.chanlun.pen import build_pens
from chanback.chanlun.types import Center, Fractal, Pen

Timeframe = Literal["1m", "5m", "15m"]


@dataclass(frozen=True)
class VisibleTF:
    # 性能：存全量 tuple + 可见截止 index（fi/pi/ci），visible() 不复制切片；
    #       latest_* 用 index 反向扫 O(k)，而非全量过滤 O(n)。fractals/pens/centers 保留切片 property 供旧访问。
    timeframe: Timeframe
    _fractals: tuple[Fractal, ...]
    _pens: tuple[Pen, ...]
    _centers: tuple[Center, ...]
    fi: int = 0
    pi: int = 0
    ci: int = 0

    @property
    def fractals(self) -> tuple[Fractal, ...]:
        return self._fractals[: self.fi]

    @property
    def pens(self) -> tuple[Pen, ...]:
        return self._pens[: self.pi]

    @property
    def centers(self) -> tuple[Center, ...]:
        return self._centers[: self.ci]

    @property
    def latest_center(self) -> Center | None:
        return self._centers[self.ci - 1] if self.ci > 0 else None

    def latest_pen(self, direction: str | None = None) -> Pen | None:
        if self.pi == 0:
            return None
        if direction is None:
            return self._pens[self.pi - 1]
        for i in range(self.pi - 1, -1, -1):
            if self._pens[i].direction == direction:
                return self._pens[i]
        return None

    def latest_fractal(self, kind: str | None = None) -> Fractal | None:
        if self.fi == 0:
            return None
        if kind is None:
            return self._fractals[self.fi - 1]
        for i in range(self.fi - 1, -1, -1):
            if self._fractals[i].kind == kind:
                return self._fractals[i]
        return None

    def latest_n_pens(self, direction: str, n: int = 2) -> list[Pen]:
        out: list[Pen] = []
        for i in range(self.pi - 1, -1, -1):
            if self._pens[i].direction == direction:
                out.append(self._pens[i])
                if len(out) == n:
                    return out
        return out

    def latest_pen_where(self, direction: str, pred) -> Pen | None:
        for i in range(self.pi - 1, -1, -1):
            p = self._pens[i]
            if p.direction == direction and pred(p):
                return p
        return None


@dataclass(frozen=True)
class VisibleSnapshot:
    ts: pd.Timestamp
    tf1m: VisibleTF
    tf5m: VisibleTF
    tf15m: VisibleTF

    def by_tf(self, tf: Timeframe) -> VisibleTF:
        return {"1m": self.tf1m, "5m": self.tf5m, "15m": self.tf15m}[tf]


@dataclass(frozen=True)
class TimeframeStructures:
    timeframe: Timeframe
    fractals: tuple[Fractal, ...]
    pens: tuple[Pen, ...]
    centers: tuple[Center, ...]
    center_initial_zd: tuple[float, ...]
    center_initial_zg: tuple[float, ...]
    _fractal_confirm: tuple[pd.Timestamp, ...] = field(default_factory=tuple)
    _pen_confirm: tuple[pd.Timestamp, ...] = field(default_factory=tuple)
    _center_confirm: tuple[pd.Timestamp, ...] = field(default_factory=tuple)

    def visible(self, ts: pd.Timestamp) -> VisibleTF:
        ts = pd.Timestamp(ts)
        # 不切片：存全量 tuple 引用 + 截止 index（O(log n) bisect + O(1) 创建，无复制）
        return VisibleTF(
            self.timeframe,
            self.fractals,
            self.pens,
            self.centers,
            bisect_right(self._fractal_confirm, ts),
            bisect_right(self._pen_confirm, ts),
            bisect_right(self._center_confirm, ts),
        )

    # 单周期 view 直接供 report/audit 的 "all_*" 使用（日线 pipeline）
    def all_fractals(self):
        return self.fractals

    def all_pens(self):
        return self.pens

    def all_centers(self):
        return self.centers


def _confirm_ts(obj) -> pd.Timestamp:
    return pd.Timestamp(getattr(obj, "confirm_ts", getattr(obj, "end_confirm_ts", None)))


def _extract_close_map(bars: pd.DataFrame) -> dict[pd.Timestamp, pd.Timestamp]:
    if "bar_close_ts" not in bars.columns:
        return {}
    return {pd.Timestamp(row.ts): pd.Timestamp(row.bar_close_ts) for row in bars.itertuples()}


def _build_timeframe(bars: pd.DataFrame, tf: Timeframe, config: dict) -> TimeframeStructures:
    close_map = _extract_close_map(bars)
    merged = merge_inclusions(bars)
    fractals = detect_fractals(merged, bar_close_ts_map=close_map)
    pens = build_pens(fractals, min_gap=int(config.get("min_merged_bars_between_fractals", 1)))
    centers, init_zd, init_zg = build_centers_with_invariants(pens)
    return TimeframeStructures(
        tf,
        tuple(fractals),
        tuple(pens),
        tuple(centers),
        tuple(init_zd),
        tuple(init_zg),
        tuple(_confirm_ts(f) for f in fractals),
        tuple(_confirm_ts(p) for p in pens),
        tuple(_confirm_ts(c) for c in centers),
    )


@dataclass(frozen=True)
class MultiFrameView:
    tf1m: TimeframeStructures
    tf5m: TimeframeStructures
    tf15m: TimeframeStructures

    def visible_at(self, ts: pd.Timestamp) -> VisibleSnapshot:
        ts = pd.Timestamp(ts)
        return VisibleSnapshot(ts, self.tf1m.visible(ts), self.tf5m.visible(ts), self.tf15m.visible(ts))

    def all_fractals(self) -> Iterator[Fractal]:
        yield from self.tf1m.fractals
        yield from self.tf5m.fractals
        yield from self.tf15m.fractals

    def all_pens(self) -> Iterator[Pen]:
        yield from self.tf1m.pens
        yield from self.tf5m.pens
        yield from self.tf15m.pens

    def all_centers(self) -> Iterator[Center]:
        yield from self.tf1m.centers
        yield from self.tf5m.centers
        yield from self.tf15m.centers

    @property
    def center_initial_zd(self) -> dict[int, float]:
        return {id(c): z for tfs in (self.tf1m, self.tf5m, self.tf15m) for c, z in zip(tfs.centers, tfs.center_initial_zd)}

    @property
    def center_initial_zg(self) -> dict[int, float]:
        return {id(c): z for tfs in (self.tf1m, self.tf5m, self.tf15m) for c, z in zip(tfs.centers, tfs.center_initial_zg)}


def build_multiframe_view(bars_1m: pd.DataFrame, bars_5m: pd.DataFrame, bars_15m: pd.DataFrame, config: dict) -> MultiFrameView:
    return MultiFrameView(_build_timeframe(bars_1m, "1m", config), _build_timeframe(bars_5m, "5m", config), _build_timeframe(bars_15m, "15m", config))


def build_day_view(bars_1d: pd.DataFrame, config: dict) -> TimeframeStructures:
    """日线单周期 view（第二阶段）。"""
    return _build_timeframe(bars_1d, "1d", config)


def latest_center(view: MultiFrameView, tf: Timeframe, ts: pd.Timestamp) -> Center | None:
    return view.visible_at(ts).by_tf(tf).latest_center


def latest_pen(view: MultiFrameView, tf: Timeframe, ts: pd.Timestamp, direction: str | None = None) -> Pen | None:
    return view.visible_at(ts).by_tf(tf).latest_pen(direction)


def regime_at(view: MultiFrameView, ts: pd.Timestamp, close_price: float) -> str:
    c = view.visible_at(ts).tf15m.latest_center
    if c is None:
        return "unknown"
    if c.zd <= close_price <= c.zg:
        return "range"
    return "uptrend" if close_price > c.zg else "downtrend"
