from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol, Tuple

import pandas as pd

FractalKind = Literal["top", "bottom"]
PenDirection = Literal["up", "down"]


class Confirmable(Protocol):
    @property
    def confirm_ts(self) -> pd.Timestamp: ...


@dataclass(frozen=True)
class Fractal:
    kind: FractalKind
    pivot_ts: pd.Timestamp
    confirm_ts: pd.Timestamp
    price: float
    index: int
    bar_close_ts: pd.Timestamp | None = None
    merged_from: tuple[int, ...] = ()


@dataclass(frozen=True)
class Pen:
    start: Fractal
    end: Fractal
    direction: PenDirection
    low: float
    high: float
    start_confirm_ts: pd.Timestamp
    end_confirm_ts: pd.Timestamp
    macd_area: float

    @property
    def confirm_ts(self) -> pd.Timestamp:
        return self.end_confirm_ts


@dataclass(frozen=True)
class Center:
    start_ts: pd.Timestamp
    end_ts: pd.Timestamp
    zd: float
    zg: float
    pen_count: int
    confirm_ts: pd.Timestamp


@dataclass(frozen=True)
class Signal:
    kind: Literal["second_buy", "third_buy", "divergence_exit"]
    ts: pd.Timestamp
    price_level: float
    stop_level: float
    reason: str
    evidence: Tuple[Confirmable, ...]
    source: Literal["strategy", "monkey", "system"] = "strategy"
