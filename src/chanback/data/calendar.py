from __future__ import annotations

import pandas as pd
import exchange_calendars as xcals


def filter_regular_hours(bars: pd.DataFrame, calendar_name: str = "XNYS") -> pd.DataFrame:
    if bars.empty:
        return bars.copy()
    work = bars.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    start = work["ts"].min().date().isoformat()
    end = work["ts"].max().date().isoformat()
    calendar = xcals.get_calendar(calendar_name)
    schedule = calendar.schedule.loc[start:end]
    if schedule.empty:
        return work.iloc[0:0].reset_index(drop=True)

    keep = pd.Series(False, index=work.index)
    for row in schedule.itertuples():
        keep |= (work["ts"] >= row.open) & (work["ts"] < row.close)
    return work.loc[keep].sort_values(["symbol", "ts"]).reset_index(drop=True)
