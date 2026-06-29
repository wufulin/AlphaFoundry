from __future__ import annotations

from dataclasses import asdict
from typing import Any

import pandas as pd

from chanback.backtrader_bollinger.config import BollingerConfig, DEFAULT_SPLITS, expand_param_grid
from chanback.backtrader_bollinger.runner import run_single_backtest


def split_bars(bars: pd.DataFrame) -> dict[str, pd.DataFrame]:
    work = bars.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    out: dict[str, pd.DataFrame] = {}
    for name, (start, end) in DEFAULT_SPLITS.items():
        start_ts = pd.Timestamp(start, tz="UTC")
        end_ts = pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
        out[name] = work[(work["ts"] >= start_ts) & (work["ts"] < end_ts)].copy().reset_index(drop=True)
    return out


def choose_best_params(rows: list[dict], constraints: dict) -> dict:
    scored = []
    for row in rows:
        candidate = dict(row)
        candidate["passes_constraints"] = _passes_constraints(candidate, constraints)
        candidate["selection_score"] = float(candidate.get("validation_sharpe", 0.0)) + float(
            candidate.get("validation_excess_return", 0.0)
        )
        scored.append(candidate)
    passing = [row for row in scored if row["passes_constraints"]]
    pool = passing if passing else scored
    if not pool:
        raise ValueError("no parameter results to choose from")
    return sorted(pool, key=lambda row: row["selection_score"], reverse=True)[0]


def run_optimization(bars: pd.DataFrame, config: BollingerConfig) -> dict:
    splits = split_bars(bars)
    rows: list[dict[str, Any]] = []
    for i, params in enumerate(expand_param_grid(config.optimization.grid)):
        params_id = f"p{i:04d}"
        merged = _strategy_params(config, params)
        row: dict[str, Any] = {"params_id": params_id, **params}
        for split_name in ("train", "validation"):
            result = run_single_backtest(
                splits[split_name],
                merged,
                config.portfolio.initial_cash,
                config.costs.commission_per_share,
                config.costs.minimum_commission,
                config.costs.slippage_bps,
            )
            row.update({f"{split_name}_{key}": value for key, value in result.metrics.items()})
        rows.append(row)
    best = choose_best_params(rows, config.optimization.constraints)
    best_params = {name: best[name] for name in config.optimization.grid}
    split_metrics = []
    for split_name, split_bars_df in splits.items():
        result = run_single_backtest(
            split_bars_df,
            _strategy_params(config, best_params),
            config.portfolio.initial_cash,
            config.costs.commission_per_share,
            config.costs.minimum_commission,
            config.costs.slippage_bps,
        )
        split_metrics.append({"split": split_name, **result.metrics})
    all_results = pd.DataFrame(rows)
    return {
        "best": best,
        "best_params": best_params,
        "optimization_results": all_results,
        "split_metrics": pd.DataFrame(split_metrics),
        "sensitivity": build_sensitivity(best_params, all_results),
    }


def build_sensitivity(best_params: dict, all_results: pd.DataFrame) -> pd.DataFrame:
    if all_results.empty:
        return pd.DataFrame(columns=["param", "value", "validation_sharpe", "validation_excess_return"])
    rows = []
    for param, best_value in best_params.items():
        subset = all_results[all_results[param] == best_value]
        for _, row in subset.iterrows():
            rows.append(
                {
                    "param": param,
                    "value": row[param],
                    "validation_sharpe": row.get("validation_sharpe", 0.0),
                    "validation_excess_return": row.get("validation_excess_return", 0.0),
                }
            )
    return pd.DataFrame(rows)


def _passes_constraints(row: dict, constraints: dict) -> bool:
    max_drawdown = float(constraints.get("max_drawdown", -1.0))
    min_trades = int(constraints.get("min_trades", 0))
    max_turnover = float(constraints.get("max_turnover", float("inf")))
    return (
        float(row.get("validation_max_drawdown", 0.0)) >= max_drawdown
        and int(row.get("validation_trade_count", 0)) >= min_trades
        and float(row.get("validation_turnover", 0.0)) <= max_turnover
    )


def _strategy_params(config: BollingerConfig, params: dict) -> dict:
    base = {
        **asdict(config.strategy),
        **asdict(config.risk),
        "risk_per_trade": config.portfolio.risk_per_trade,
        "max_position_pct": config.portfolio.max_position_pct,
        "min_trade_shares": config.portfolio.min_trade_shares,
    }
    base.update(params)
    return base
