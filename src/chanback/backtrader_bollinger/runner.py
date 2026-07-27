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


class PerShareCommissionInfo(bt.CommInfoBase):
    params = (
        ("commission", 0.0),
        ("minimum", 0.0),
        ("stocklike", True),
        ("commtype", bt.CommInfoBase.COMM_FIXED),
    )

    def _getcommission(self, size, price, pseudoexec):
        if size == 0:
            return 0.0
        raw = abs(size) * float(self.p.commission)
        return max(raw, float(self.p.minimum))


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
        cerebro.broker.addcommissioninfo(
            PerShareCommissionInfo(
                commission=float(commission_per_share),
                minimum=float(minimum_commission),
            )
        )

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
    trades = list(strategy.trades)
    commission_paid = _trade_commission_paid(trades)
    metrics = compute_strategy_metrics(equity_series, trades, bars, initial_cash, commission_paid, 0.0)
    metrics = {
        **metrics,
        "initial_cash": float(initial_cash),
        "ending_equity": float(cerebro.broker.getvalue()),
    }
    return BacktraderRunResult(
        trades=trades,
        signals=list(strategy.signals),
        equity_curve=equity,
        metrics=metrics,
    )


def _trade_commission_paid(trades: list[dict[str, Any]]) -> float:
    return float(
        sum(float(trade.get("entry_commission", 0.0)) + float(trade.get("exit_commission", 0.0)) for trade in trades)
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
    strategy_params: dict[str, Any] | None = None,
) -> BacktraderRunResult:
    benchmark_params = strategy_params or _default_benchmark_params()
    if name == "buy_hold":
        result = _run_buy_hold(bars, initial_cash, commission_per_share, minimum_commission, slippage_bps)
    elif name == "no_volume":
        result = run_single_backtest(
            bars,
            {**benchmark_params, "volume_confirmation": "off"},
            initial_cash,
            commission_per_share,
            minimum_commission,
            slippage_bps,
        )
    elif name == "no_bandwidth":
        result = run_single_backtest(
            bars,
            {**benchmark_params, "bandwidth_lookback": 1, "bandwidth_quantile": 1.0},
            initial_cash,
            commission_per_share,
            minimum_commission,
            slippage_bps,
        )
    elif name == "long_only":
        result = run_single_backtest(
            bars,
            {**benchmark_params, "allow_short": False},
            initial_cash,
            commission_per_share,
            minimum_commission,
            slippage_bps,
        )
    elif name == "donchian":
        result = _run_donchian(bars, initial_cash, commission_per_share, minimum_commission, slippage_bps, donchian_period)
    else:
        raise ValueError(f"unknown benchmark: {name}")
    result.metrics["benchmark_name"] = name
    return result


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


def _run_donchian(
    bars: pd.DataFrame,
    initial_cash: float,
    commission_per_share: float,
    minimum_commission: float,
    slippage_bps: int,
    period: int,
) -> BacktraderRunResult:
    work = bars.sort_values("ts").reset_index(drop=True).copy()
    if work.empty:
        equity = pd.Series(dtype=float)
        metrics = compute_strategy_metrics(equity, [], work, initial_cash, 0.0, 0.0)
        return BacktraderRunResult([], [], pd.DataFrame(columns=["ts", "equity"]), metrics)

    cash = float(initial_cash)
    shares = 0
    entry_price = 0.0
    trades: list[dict[str, Any]] = []
    signals: list[dict[str, Any]] = []
    equity_rows: list[dict[str, Any]] = []
    commission_paid = 0.0
    for i, row in work.iterrows():
        close = float(row["close"])
        ts = pd.Timestamp(row["ts"])
        if i >= period:
            prev = work.iloc[i - period : i]
            upper = float(prev["high"].max())
            lower = float(prev["low"].min())
            if shares == 0 and close > upper:
                fill = close * (1 + slippage_bps / 10000)
                shares = int(cash // fill)
                commission = max(shares * commission_per_share, minimum_commission) if shares else 0.0
                cash -= shares * fill + commission
                commission_paid += commission
                entry_price = fill
                signals.append({"ts": str(ts), "signal_type": "donchian_long_entry", "close": close})
            elif shares > 0 and close < lower:
                fill = close * (1 - slippage_bps / 10000)
                commission = max(shares * commission_per_share, minimum_commission)
                cash += shares * fill - commission
                commission_paid += commission
                trades.append(
                    {
                        "side": "long",
                        "entry_ts": "",
                        "entry_price": entry_price,
                        "exit_ts": str(ts),
                        "exit_price": fill,
                        "size": shares,
                        "pnl": (fill - entry_price) * shares - commission,
                        "gross_value": entry_price * shares,
                        "exit_reason": "donchian_exit",
                    }
                )
                shares = 0
                signals.append({"ts": str(ts), "signal_type": "donchian_long_exit", "close": close})
        equity_rows.append({"ts": ts, "equity": cash + shares * close})

    if shares > 0:
        last = work.iloc[-1]
        fill = float(last["close"])
        trades.append(
            {
                "side": "long",
                "entry_ts": "",
                "entry_price": entry_price,
                "exit_ts": str(pd.Timestamp(last["ts"])),
                "exit_price": fill,
                "size": shares,
                "pnl": (fill - entry_price) * shares,
                "gross_value": entry_price * shares,
                "exit_reason": "end",
            }
        )
        equity_rows[-1]["equity"] = cash + shares * fill

    equity_df = pd.DataFrame(equity_rows)
    equity = pd.Series(equity_df["equity"].to_numpy(), index=pd.to_datetime(equity_df["ts"], utc=True))
    metrics = compute_strategy_metrics(equity, trades, work, initial_cash, commission_paid, 0.0)
    return BacktraderRunResult(trades, signals, equity_df, metrics)


def _default_benchmark_params() -> dict[str, Any]:
    return {
        "bb_period": 20,
        "bb_devfactor": 2.0,
        "bandwidth_lookback": 120,
        "bandwidth_quantile": 0.10,
        "volume_sma_period": 20,
        "volume_multiplier": 1.2,
        "atr_period": 14,
        "stop_loss_atr": 2.0,
        "trailing_atr": 3.0,
        "take_profit_atr": None,
        "max_holding_days": 30,
        "breakout_buffer_bps": 0,
        "risk_per_trade": 0.01,
        "max_position_pct": 0.95,
        "min_trade_shares": 1,
        "allow_short": True,
        "volume_winsorize_quantile": None,
        "volume_confirmation": "relative",
        "volume_zscore_threshold": 0.0,
        "trend_filter": "off",
        "trend_period": 120,
        "trend_slope_lookback": 20,
    }


def run_research_pipeline(
    bars: pd.DataFrame,
    config: BollingerConfig,
    metadata: dict,
    data_quality: DataQuality,
) -> dict:
    from chanback.backtrader_bollinger.optimize import run_optimization

    optimization = run_optimization(bars, config)
    best_params = {
        **optimization["best_params"],
        "params_id": optimization["best"].get("params_id", ""),
        "selection_score": optimization["best"].get("selection_score", 0.0),
        "pareto_front": optimization["best"].get("pareto_front", False),
        "positive_development_folds": optimization["best"].get("positive_development_folds", 0),
        "median_development_beta_adjusted_information_ratio": optimization["best"].get(
            "median_development_beta_adjusted_information_ratio", 0.0
        ),
        "worst_development_beta_adjusted_information_ratio": optimization["best"].get(
            "worst_development_beta_adjusted_information_ratio", 0.0
        ),
        "worst_development_annualized_alpha": optimization["best"].get(
            "worst_development_annualized_alpha", 0.0
        ),
        "worst_development_volatility_matched_excess_return": optimization["best"].get(
            "worst_development_volatility_matched_excess_return", 0.0
        ),
        "development_ir_gap": optimization["best"].get("development_ir_gap", 0.0),
    }
    main = run_single_backtest(
        bars,
        _research_params(config, optimization["best_params"]),
        config.portfolio.initial_cash,
        config.costs.commission_per_share,
        config.costs.minimum_commission,
        config.costs.slippage_bps,
    )
    benchmark_metrics = _benchmark_metrics(bars, config, optimization["best_params"])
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
            "slippage_scenarios_bps": list(config.costs.slippage_scenarios_bps),
            "optimization_objective": config.optimization.objective,
            "selection_splits": ["train", "validation"],
            "holdout_splits": ["test", "forward"],
            "benchmark_ablation_base": "selected_params",
            "allow_short": config.strategy.allow_short,
            "breakout_buffer_bps": config.strategy.breakout_buffer_bps,
            "volume_winsorize_quantile": config.strategy.volume_winsorize_quantile,
            "volume_confirmation": config.strategy.volume_confirmation,
            "volume_zscore_threshold": config.strategy.volume_zscore_threshold,
            "trend_filter": config.strategy.trend_filter,
            "trend_period": config.strategy.trend_period,
            "trend_slope_lookback": config.strategy.trend_slope_lookback,
            "max_holding_days": config.risk.max_holding_days,
            "atr_period": config.risk.atr_period,
            "stop_loss_atr": config.risk.stop_loss_atr,
            "trailing_atr": config.risk.trailing_atr,
            "take_profit_atr": config.risk.take_profit_atr,
        },
        "data_quality": [data_quality.to_dict()],
        "best_params": best_params,
        "optimization_results": optimization["optimization_results"],
        "sensitivity": optimization["sensitivity"],
        "cost_sensitivity": optimization["cost_sensitivity"],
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


def _benchmark_metrics(bars: pd.DataFrame, config: BollingerConfig, best_params: dict) -> list[dict]:
    names = []
    if config.benchmarks.run_buy_hold:
        names.append("buy_hold")
    if config.benchmarks.run_no_volume:
        names.append("no_volume")
    if config.benchmarks.run_no_bandwidth:
        names.append("no_bandwidth")
    if config.benchmarks.run_long_only:
        names.append("long_only")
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
            _research_params(config, best_params),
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
