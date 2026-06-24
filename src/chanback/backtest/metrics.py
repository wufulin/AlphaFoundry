from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from chanback.backtest.orders import BacktestResult


def _latest_center_zg(view, ts):
    if view is None:
        return None
    center = view.visible_at(ts).tf15m.latest_center
    return center.zg if center is not None else None


def _regime_defined_pct(view, bars: pd.DataFrame) -> float | None:
    if view is None:
        return None
    if len(bars) == 0:
        return 0.0
    return sum(1 for ts in bars.sort_values("ts")["ts"] if _latest_center_zg(view, pd.Timestamp(ts)) is not None) / len(bars)


def _timed_buy_hold_return(view, bars: pd.DataFrame) -> float | None:
    if view is None:
        return None
    work = bars.sort_values("ts")
    eq = 1.0
    prev = None
    in_market = False
    for ts, close in zip(work["ts"], work["close"]):
        ts = pd.Timestamp(ts)
        close = float(close)
        if prev is None:
            zg = _latest_center_zg(view, ts)
            in_market = zg is not None and close > zg
            prev = close
            continue
        if in_market:
            eq *= close / prev
        zg = _latest_center_zg(view, ts)
        in_market = zg is not None and close > zg
        prev = close
    return eq - 1


def compute_metrics(result: BacktestResult, bars: pd.DataFrame, initial_cash: float, view=None) -> dict:
    eq = result.equity_curve.dropna()
    ending_equity = float(eq.iloc[-1]) if len(eq) else initial_cash
    total_return = ending_equity / initial_cash - 1
    running_max = eq.cummax()
    dd = (eq - running_max) / running_max
    max_drawdown = float(dd.min()) if len(dd) else 0.0
    daily = eq.resample("1B").last().dropna().pct_change().dropna() if len(eq) else pd.Series(dtype=float)
    sharpe = float(daily.mean() / daily.std() * math.sqrt(252)) if len(daily) > 1 and daily.std() > 0 else 0.0

    trades = result.trades
    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    gross_profit = sum(t.pnl for t in wins)
    gross_loss = -sum(t.pnl for t in losses)
    rth = bars.sort_values("ts")
    bar_ts = pd.to_datetime(rth["ts"], utc=True) if "ts" in rth else pd.Series(dtype="datetime64[ns, UTC]")
    held_bars = sum(int(((bar_ts >= t.entry_ts) & (bar_ts <= t.exit_ts)).sum()) for t in trades) if len(bar_ts) else 0
    bh = float(rth.iloc[-1]["close"]) / float(rth.iloc[0]["open"]) - 1 if len(rth) else 0.0

    return {
        "period_start": str(rth["ts"].min()) if len(rth) else "",
        "period_end": str(rth["ts"].max()) if len(rth) else "",
        "initial_cash": initial_cash,
        "ending_equity": ending_equity,
        "total_return": total_return,
        "benchmark_buy_hold_return": bh,
        "benchmark_timed_buy_hold_return": _timed_buy_hold_return(view, bars),
        "regime_defined_pct": _regime_defined_pct(view, bars),
        "max_drawdown": max_drawdown,
        "sharpe": sharpe,
        "trade_count": len(trades),
        "win_rate": len(wins) / len(trades) if trades else 0.0,
        "profit_factor": gross_profit / gross_loss if gross_loss > 0 else float("inf"),
        "average_trade_bps": float(np.mean([t.pnl_bps for t in trades])) if trades else 0.0,
        "average_holding_minutes": float(np.mean([t.holding_minutes for t in trades])) if trades else 0.0,
        "exposure_time_pct": held_bars / len(rth) if len(rth) else 0.0,
        "turnover": sum(t.entry_price * t.shares + t.exit_price * t.shares for t in trades) / initial_cash,
        "commission_paid": result.commission_paid,
        "slippage_paid": result.slippage_paid,
    }


def write_metrics(metrics: dict, out_path: Path) -> None:
    out_path.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
