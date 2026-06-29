from __future__ import annotations

import math

import numpy as np
import pandas as pd


def compute_strategy_metrics(
    equity: pd.Series,
    trades: list[dict],
    bars: pd.DataFrame,
    initial_cash: float,
    commission_paid: float,
    slippage_paid: float,
) -> dict:
    eq = equity.dropna().sort_index()
    ending_equity = float(eq.iloc[-1]) if len(eq) else float(initial_cash)
    total_return = ending_equity / float(initial_cash) - 1

    running_max = eq.cummax() if len(eq) else pd.Series(dtype=float)
    drawdown = (eq - running_max) / running_max if len(eq) else pd.Series(dtype=float)
    max_drawdown = float(drawdown.min()) if len(drawdown) else 0.0

    daily_returns = eq.resample("1D").last().dropna().pct_change().dropna() if len(eq) else pd.Series(dtype=float)
    sharpe = _sharpe(daily_returns)
    annual_return = _annual_return(eq, total_return)
    calmar = annual_return / abs(max_drawdown) if max_drawdown < 0 else 0.0

    pnl = [float(t.get("pnl", 0.0)) for t in trades]
    wins = [x for x in pnl if x > 0]
    losses = [x for x in pnl if x <= 0]
    gross_profit = sum(wins)
    gross_loss = -sum(losses)
    gross_value = sum(float(t.get("gross_value", 0.0)) for t in trades)
    buy_hold_return = _buy_hold_return(bars)

    return {
        "annual_return": float(annual_return),
        "total_return": float(total_return),
        "ending_equity": ending_equity,
        "max_drawdown": max_drawdown,
        "sharpe": sharpe,
        "calmar": float(calmar),
        "win_rate": len(wins) / len(trades) if trades else 0.0,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else float("inf") if gross_profit > 0 else 0.0,
        "average_pnl": float(np.mean(pnl)) if pnl else 0.0,
        "average_holding_days": float(np.mean([float(t.get("holding_days", 0.0)) for t in trades])) if trades else 0.0,
        "trade_count": len(trades),
        "turnover": gross_value / float(initial_cash) if initial_cash else 0.0,
        "commission_paid": float(commission_paid),
        "slippage_paid": float(slippage_paid),
        "buy_hold_return": buy_hold_return,
        "excess_return": float(total_return - buy_hold_return),
        "information_ratio": 0.0,
    }


def _sharpe(returns: pd.Series) -> float:
    if len(returns) < 2:
        return 0.0
    std = float(returns.std())
    if std <= 0 or math.isnan(std):
        return 0.0
    return float(returns.mean() / std * math.sqrt(252))


def _annual_return(equity: pd.Series, total_return: float) -> float:
    if len(equity) < 2:
        return float(total_return)
    days = max((equity.index[-1] - equity.index[0]).days, 1)
    return float((1 + total_return) ** (365 / days) - 1)


def _buy_hold_return(bars: pd.DataFrame) -> float:
    if bars.empty:
        return 0.0
    work = bars.sort_values("ts")
    first = float(work.iloc[0]["open"])
    last = float(work.iloc[-1]["close"])
    return last / first - 1 if first > 0 else 0.0
