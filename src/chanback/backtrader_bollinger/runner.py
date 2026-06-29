from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import backtrader as bt
import pandas as pd

from chanback.backtrader_bollinger.strategy import BollingerBandwidthStrategy


@dataclass(frozen=True)
class BacktraderRunResult:
    trades: list[dict[str, Any]]
    signals: list[dict[str, Any]]
    equity_curve: pd.DataFrame
    metrics: dict[str, Any]


def run_single_backtest(
    bars: pd.DataFrame,
    params: dict[str, Any],
    initial_cash: float,
    commission_per_share: float,
    minimum_commission: float,
    slippage_bps: int,
) -> BacktraderRunResult:
    cerebro = bt.Cerebro(stdstats=False)
    cerebro.broker.setcash(float(initial_cash))
    if slippage_bps:
        cerebro.broker.set_slippage_perc(float(slippage_bps) / 10000)
    if commission_per_share or minimum_commission:
        cerebro.broker.setcommission(commission=0.0)

    cerebro.adddata(_pandas_feed(bars))
    cerebro.addstrategy(BollingerBandwidthStrategy, **params)
    strategies = cerebro.run()
    strategy = strategies[0]
    equity = pd.DataFrame(strategy.equity)
    metrics = {
        "initial_cash": float(initial_cash),
        "ending_equity": float(cerebro.broker.getvalue()),
        "trade_count": len(strategy.trades),
    }
    return BacktraderRunResult(
        trades=list(strategy.trades),
        signals=list(strategy.signals),
        equity_curve=equity,
        metrics=metrics,
    )


def _pandas_feed(bars: pd.DataFrame):
    work = bars.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True).dt.tz_localize(None)
    work = work.sort_values("ts").set_index("ts")
    return bt.feeds.PandasData(
        dataname=work,
        open="open",
        high="high",
        low="low",
        close="close",
        volume="volume",
        openinterest=None,
    )
