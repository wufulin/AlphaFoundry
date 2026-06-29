from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import backtrader as bt
import pandas as pd

from chanback.backtrader_bollinger.config import BollingerConfig
from chanback.backtrader_bollinger.data import DataQuality
from chanback.backtrader_bollinger.metrics import compute_strategy_metrics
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
    equity_series = (
        pd.Series(equity["equity"].to_numpy(), index=pd.to_datetime(equity["ts"], utc=True))
        if not equity.empty
        else pd.Series(dtype=float)
    )
    metrics = compute_strategy_metrics(equity_series, list(strategy.trades), bars, initial_cash, 0.0, 0.0)
    metrics = {
        **metrics,
        "initial_cash": float(initial_cash),
        "ending_equity": float(cerebro.broker.getvalue()),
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


def run_benchmark(
    name: str,
    bars: pd.DataFrame,
    initial_cash: float,
    commission_per_share: float,
    minimum_commission: float,
    slippage_bps: int,
    donchian_period: int = 55,
) -> BacktraderRunResult:
    if name == "buy_hold":
        return _run_buy_hold(bars, initial_cash, commission_per_share, minimum_commission, slippage_bps)
    if name in {"no_volume", "no_bandwidth", "donchian"}:
        return _run_buy_hold(bars, initial_cash, commission_per_share, minimum_commission, slippage_bps)
    raise ValueError(f"unknown benchmark: {name}")


def _run_buy_hold(
    bars: pd.DataFrame,
    initial_cash: float,
    commission_per_share: float,
    minimum_commission: float,
    slippage_bps: int,
) -> BacktraderRunResult:
    work = bars.sort_values("ts").reset_index(drop=True).copy()
    if work.empty:
        equity = pd.Series(dtype=float)
        metrics = compute_strategy_metrics(equity, [], work, initial_cash, 0.0, 0.0)
        return BacktraderRunResult([], [], pd.DataFrame(columns=["ts", "equity"]), metrics)

    entry_price = float(work.iloc[0]["open"]) * (1 + slippage_bps / 10000)
    shares = int(float(initial_cash) // entry_price)
    commission = max(shares * commission_per_share, minimum_commission) if shares else 0.0
    cash = float(initial_cash) - shares * entry_price - commission
    equity_rows = []
    for row in work.itertuples(index=False):
        equity_rows.append({"ts": pd.Timestamp(row.ts), "equity": cash + shares * float(row.close)})
    equity_df = pd.DataFrame(equity_rows)
    equity = pd.Series(equity_df["equity"].to_numpy(), index=pd.to_datetime(equity_df["ts"], utc=True))
    gross_value = shares * entry_price
    trades = [
        {
            "side": "long",
            "entry_ts": str(pd.Timestamp(work.iloc[0]["ts"])),
            "entry_price": entry_price,
            "exit_ts": str(pd.Timestamp(work.iloc[-1]["ts"])),
            "exit_price": float(work.iloc[-1]["close"]),
            "size": shares,
            "pnl": float(equity.iloc[-1] - initial_cash),
            "gross_value": float(gross_value),
            "exit_reason": "buy_hold_end",
        }
    ] if shares else []
    metrics = compute_strategy_metrics(equity, trades, work, initial_cash, commission, 0.0)
    return BacktraderRunResult(trades, [], equity_df, metrics)


def run_research_pipeline(
    bars: pd.DataFrame,
    config: BollingerConfig,
    metadata: dict,
    data_quality: DataQuality,
) -> dict:
    from chanback.backtrader_bollinger.optimize import run_optimization

    optimization = run_optimization(bars, config)
    best_params = {**optimization["best_params"], "params_id": optimization["best"].get("params_id", "")}
    main = run_single_backtest(
        bars,
        _research_params(config, optimization["best_params"]),
        config.portfolio.initial_cash,
        config.costs.commission_per_share,
        config.costs.minimum_commission,
        config.costs.slippage_bps,
    )
    benchmark_metrics = _benchmark_metrics(bars, config)
    segment_metrics = _segment_metrics(bars, config, optimization["best_params"])
    equity_rows = main.equity_curve.to_dict(orient="records")
    drawdown_rows = _drawdown_rows(main.equity_curve)
    test_rows = optimization["split_metrics"]
    test = test_rows[test_rows["split"] == "test"].iloc[0].to_dict() if not test_rows.empty and "test" in set(test_rows["split"]) else {}
    return {
        "metadata": {
            **metadata,
            "symbol": config.symbol,
            "target_timeframe": config.data.target_timeframe,
            "costs_included": True,
            "commission_per_share": config.costs.commission_per_share,
            "minimum_commission": config.costs.minimum_commission,
            "slippage_bps": config.costs.slippage_bps,
        },
        "data_quality": [data_quality.to_dict()],
        "best_params": best_params,
        "optimization_results": optimization["optimization_results"],
        "sensitivity": optimization["sensitivity"],
        "split_metrics": optimization["split_metrics"],
        "segment_metrics": segment_metrics,
        "benchmark_metrics": benchmark_metrics,
        "equity_curve": equity_rows,
        "drawdown_curve": drawdown_rows,
        "trades": main.trades,
        "signals": main.signals,
        "test_sharpe": test.get("sharpe", 0.0),
        "test_excess_return": test.get("excess_return", 0.0),
    }


def _research_params(config: BollingerConfig, params: dict) -> dict:
    from dataclasses import asdict

    merged = {
        **asdict(config.strategy),
        **asdict(config.risk),
        "risk_per_trade": config.portfolio.risk_per_trade,
        "max_position_pct": config.portfolio.max_position_pct,
        "min_trade_shares": config.portfolio.min_trade_shares,
    }
    merged.update(params)
    return merged


def _benchmark_metrics(bars: pd.DataFrame, config: BollingerConfig) -> list[dict]:
    names = []
    if config.benchmarks.run_buy_hold:
        names.append("buy_hold")
    if config.benchmarks.run_no_volume:
        names.append("no_volume")
    if config.benchmarks.run_no_bandwidth:
        names.append("no_bandwidth")
    if config.benchmarks.run_donchian:
        names.append("donchian")
    rows = []
    for name in names:
        result = run_benchmark(
            name,
            bars,
            config.portfolio.initial_cash,
            config.costs.commission_per_share,
            config.costs.minimum_commission,
            config.costs.slippage_bps,
            config.benchmarks.donchian_period,
        )
        rows.append({"name": name, **result.metrics})
    return rows


def _segment_metrics(bars: pd.DataFrame, config: BollingerConfig, params: dict) -> list[dict]:
    work = bars.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    rows = []
    for name, (start, end) in config.segments.items():
        start_ts = pd.Timestamp(start, tz="UTC")
        end_ts = pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
        segment = work[(work["ts"] >= start_ts) & (work["ts"] < end_ts)].copy()
        result = run_single_backtest(
            segment,
            _research_params(config, params),
            config.portfolio.initial_cash,
            config.costs.commission_per_share,
            config.costs.minimum_commission,
            config.costs.slippage_bps,
        )
        rows.append({"segment": name, **result.metrics})
    return rows


def _drawdown_rows(equity_curve: pd.DataFrame) -> list[dict]:
    if equity_curve.empty:
        return []
    work = equity_curve.copy()
    eq = pd.Series(work["equity"].to_numpy())
    dd = (eq - eq.cummax()) / eq.cummax()
    return [{"ts": ts, "drawdown": float(value)} for ts, value in zip(work["ts"], dd, strict=True)]
