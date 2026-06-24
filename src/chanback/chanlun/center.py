from __future__ import annotations

from chanback.chanlun.types import Center, Pen


def build_centers_with_invariants(pens: list[Pen]) -> tuple[list[Center], list[float], list[float]]:
    centers: list[Center] = []
    init_zd: list[float] = []
    init_zg: list[float] = []
    i = 0
    while i + 2 < len(pens):
        window = pens[i : i + 3]
        zd = max(p.low for p in window)
        zg = min(p.high for p in window)
        if zg > zd:
            end = i + 3
            while end < len(pens):
                nxt = pens[end]
                if nxt.low <= zg and nxt.high >= zd:
                    end += 1
                    continue
                break
            centers.append(Center(window[0].start_confirm_ts, pens[end - 1].end_confirm_ts, zd, zg, end - i, window[2].confirm_ts))
            init_zd.append(zd)
            init_zg.append(zg)
            i = end
        else:
            i += 1
    return centers, init_zd, init_zg


def build_centers(pens: list[Pen]) -> list[Center]:
    return build_centers_with_invariants(pens)[0]
