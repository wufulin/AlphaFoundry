from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import pandas as pd

ExitReason = Literal["stop_loss", "structure_exit", "divergence_exit", "time_flat"]


@dataclass(frozen=True)
class Position:
    symbol: str
    entry_ts: pd.Timestamp
    entry_price: float
    shares: int
    stop_level: float
    structure_exit_level: float | None
    entry_commission: float
    entry_signal_ts: pd.Timestamp
    entry_signal_kind: str
    entry_reason: str
    entry_trading_date: str


@dataclass(frozen=True)
class Trade:
    symbol: str
    entry_ts: pd.Timestamp
    entry_price: float
    exit_ts: pd.Timestamp
    exit_price: float
    shares: int
    exit_reason: ExitReason
    entry_signal_ts: pd.Timestamp
    entry_signal_kind: str
    pnl: float
    pnl_bps: float
    holding_minutes: int


@dataclass(frozen=True)
class BacktestResult:
    trades: list[Trade]
    equity_curve: pd.Series
    cash_curve: pd.Series
    commission_paid: float
    slippage_paid: float
    skipped_entry_signals: int
    signal_count: int
