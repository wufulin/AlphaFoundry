from __future__ import annotations

from chanback.chanlun.types import Fractal, Pen


def _direction(start: Fractal, end: Fractal) -> str | None:
    if start.kind == "bottom" and end.kind == "top":
        return "up"
    if start.kind == "top" and end.kind == "bottom":
        return "down"
    return None


def _more_extreme(new: Fractal, old: Fractal) -> bool:
    if new.kind == "top":
        return new.price > old.price
    return new.price < old.price


def build_pens(fractals: list[Fractal], min_gap: int = 1) -> list[Pen]:
    selected: list[Fractal] = []
    for f in sorted(fractals, key=lambda item: item.pivot_ts):
        if not selected:
            selected.append(f)
            continue
        last = selected[-1]
        if f.kind == last.kind:
            if _more_extreme(f, last):
                selected[-1] = f
            continue
        if f.index - last.index < min_gap:
            continue
        selected.append(f)

    pens: list[Pen] = []
    for start, end in zip(selected, selected[1:]):
        direction = _direction(start, end)
        if direction is None:
            continue
        low = min(start.price, end.price)
        high = max(start.price, end.price)
        macd_area = abs(end.price - start.price)
        pens.append(Pen(start, end, direction, low, high, start.confirm_ts, end.confirm_ts, macd_area))
    return pens
