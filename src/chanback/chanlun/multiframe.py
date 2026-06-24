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
    timeframe: Timeframe
    fractals: tuple[Fractal, ...]
    pens: tuple[Pen, ...]
    centers: tuple[Center, ...]

    @property
    def latest_center(self) -> Center | None:
        return self.centers[-1] if self.centers else None

    def latest_pen(self, direction: str | None = None) -> Pen | None:
        seq = self.pens if direction is None else tuple(p for p in self.pens if p.direction == direction)
        return seq[-1] if seq else None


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
        fi = bisect_right(self._fractal_confirm, ts)
        pi = bisect_right(self._pen_confirm, ts)
        ci = bisect_right(self._center_confirm, ts)
        return VisibleTF(self.timeframe, self.fractals[:fi], self.pens[:pi], self.centers[:ci])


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
