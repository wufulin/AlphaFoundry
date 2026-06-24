from __future__ import annotations

from typing import Iterable

import pandas as pd

BAR_COLUMNS = ["symbol", "ts", "open", "high", "low", "close", "volume"]


def normalize_bars(df: pd.DataFrame, required: Iterable[str] = BAR_COLUMNS) -> pd.DataFrame:
    missing = [col for col in required if col not in df.columns]
    if missing:
        raise ValueError(f"missing bar columns: {missing}")
    out = df.loc[:, list(required)].copy()
    out["ts"] = pd.to_datetime(out["ts"], utc=True)
    for col in ("open", "high", "low", "close", "volume"):
        out[col] = pd.to_numeric(out[col])
    return out.sort_values(["symbol", "ts"]).drop_duplicates(["symbol", "ts"]).reset_index(drop=True)
