from __future__ import annotations

from dataclasses import asdict
from typing import Any

import pandas as pd

from chanback.backtrader_bollinger.config import BollingerConfig, DEFAULT_SPLITS, expand_param_grid
from chanback.backtrader_bollinger.runner import run_single_backtest

DEVELOPMENT_SPLITS = ("train", "validation")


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
    return choose_best_candidate(rows, constraints, candidate_label="parameter", identifier="params_id")


def choose_best_candidate(
    rows: list[dict],
    constraints: dict,
    candidate_label: str = "candidate",
    identifier: str = "candidate_id",
) -> dict:
    scored = score_candidates(rows, constraints)
    if not scored:
        raise ValueError(f"no {candidate_label} results to choose from")
    passing = [row for row in scored if row["passes_constraints"]]
    if not passing:
        raise ValueError(f"no {candidate_label} results passed constraints")
    pareto = [row for row in passing if row["pareto_front"]]
    return sorted(
        pareto,
        key=lambda row: (
            -float(row["selection_score"]),
            -float(row["worst_development_beta_adjusted_information_ratio"]),
            -float(row["median_development_beta_adjusted_information_ratio"]),
            str(row.get(identifier, "")),
        ),
    )[0]


def run_optimization(bars: pd.DataFrame, config: BollingerConfig) -> dict:
    splits = split_bars(bars)
    rows: list[dict[str, Any]] = []
    for i, params in enumerate(expand_param_grid(config.optimization.grid)):
        params_id = f"p{i:04d}"
        merged = build_strategy_params(config, params)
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
    scored_rows = score_candidates(rows, config.optimization.constraints)
    best = choose_best_params(scored_rows, config.optimization.constraints)
    best_params = {name: best[name] for name in config.optimization.grid}
    split_metrics = []
    for split_name, split_bars_df in splits.items():
        result = run_single_backtest(
            split_bars_df,
            build_strategy_params(config, best_params),
            config.portfolio.initial_cash,
            config.costs.commission_per_share,
            config.costs.minimum_commission,
            config.costs.slippage_bps,
        )
        split_metrics.append({"split": split_name, **result.metrics})
    all_results = pd.DataFrame(scored_rows)
    return {
        "best": best,
        "best_params": best_params,
        "optimization_results": all_results,
        "split_metrics": pd.DataFrame(split_metrics),
        "sensitivity": build_sensitivity(best_params, all_results),
        "cost_sensitivity": build_cost_sensitivity(bars, config, best_params),
    }


def build_sensitivity(best_params: dict, all_results: pd.DataFrame) -> pd.DataFrame:
    if all_results.empty:
        return pd.DataFrame(
            columns=[
                "param",
                "value",
                "selected_value",
                "candidate_count",
                "median_train_beta_adjusted_information_ratio",
                "median_validation_beta_adjusted_information_ratio",
                "median_validation_annualized_alpha",
                "constraint_pass_rate",
            ]
        )
    rows = []
    for param, best_value in best_params.items():
        for value, subset in all_results.groupby(param, dropna=False):
            rows.append(
                {
                    "param": param,
                    "value": value,
                    "selected_value": value == best_value,
                    "candidate_count": len(subset),
                    "median_train_beta_adjusted_information_ratio": _median_column(
                        subset, "train_beta_adjusted_information_ratio"
                    ),
                    "median_validation_beta_adjusted_information_ratio": _median_column(
                        subset, "validation_beta_adjusted_information_ratio"
                    ),
                    "median_validation_annualized_alpha": _median_column(
                        subset, "validation_annualized_alpha"
                    ),
                    "constraint_pass_rate": float(subset["passes_constraints"].mean()),
                }
            )
    return pd.DataFrame(rows)


def build_cost_sensitivity(bars: pd.DataFrame, config: BollingerConfig, best_params: dict) -> list[dict]:
    splits = split_bars(bars)
    scenarios = sorted({config.costs.slippage_bps, *config.costs.slippage_scenarios_bps})
    strategy_params = build_strategy_params(config, best_params)
    rows = []
    for split_name, split_frame in splits.items():
        for slippage_bps in scenarios:
            result = run_single_backtest(
                split_frame,
                strategy_params,
                config.portfolio.initial_cash,
                config.costs.commission_per_share,
                config.costs.minimum_commission,
                slippage_bps,
            )
            rows.append(
                {
                    "split": split_name,
                    "slippage_bps": slippage_bps,
                    **result.metrics,
                }
            )
    return rows


def score_candidates(rows: list[dict], constraints: dict) -> list[dict]:
    if not rows:
        return []

    scored = []
    for row in rows:
        candidate = dict(row)
        development_ir = [
            float(candidate.get(f"{split}_beta_adjusted_information_ratio", 0.0))
            for split in DEVELOPMENT_SPLITS
        ]
        development_alpha = [
            float(candidate.get(f"{split}_annualized_alpha", 0.0))
            for split in DEVELOPMENT_SPLITS
        ]
        development_volatility_matched_excess = [
            float(candidate.get(f"{split}_volatility_matched_excess_return", 0.0))
            for split in DEVELOPMENT_SPLITS
        ]
        development_drawdown = [
            float(candidate.get(f"{split}_max_drawdown", 0.0))
            for split in DEVELOPMENT_SPLITS
        ]
        development_turnover = [
            float(candidate.get(f"{split}_turnover", 0.0))
            for split in DEVELOPMENT_SPLITS
        ]
        candidate.update(
            {
                "positive_development_folds": sum(
                    ir > 0 and alpha > 0
                    for ir, alpha in zip(development_ir, development_alpha, strict=True)
                ),
                "median_development_beta_adjusted_information_ratio": float(
                    pd.Series(development_ir).median()
                ),
                "worst_development_beta_adjusted_information_ratio": min(development_ir),
                "median_development_annualized_alpha": float(pd.Series(development_alpha).median()),
                "worst_development_annualized_alpha": min(development_alpha),
                "positive_volatility_matched_development_folds": sum(
                    value > 0 for value in development_volatility_matched_excess
                ),
                "median_development_volatility_matched_excess_return": float(
                    pd.Series(development_volatility_matched_excess).median()
                ),
                "worst_development_volatility_matched_excess_return": min(
                    development_volatility_matched_excess
                ),
                "worst_development_max_drawdown": min(development_drawdown),
                "max_development_turnover": max(development_turnover),
                "development_ir_gap": abs(development_ir[0] - development_ir[1]),
            }
        )
        candidate["passes_constraints"] = _passes_constraints(candidate, constraints)
        scored.append(candidate)

    passing_indexes = [index for index, row in enumerate(scored) if row["passes_constraints"]]
    if not passing_indexes:
        for row in scored:
            row["selection_score"] = 0.0
            row["pareto_front"] = False
        return scored

    passing = pd.DataFrame([scored[index] for index in passing_indexes])
    rank_specs = {
        "median_development_beta_adjusted_information_ratio": (0.20, True),
        "worst_development_beta_adjusted_information_ratio": (0.20, True),
        "median_development_annualized_alpha": (0.10, True),
        "worst_development_annualized_alpha": (0.10, True),
        "median_development_volatility_matched_excess_return": (0.10, True),
        "worst_development_volatility_matched_excess_return": (0.10, True),
        "worst_development_max_drawdown": (0.08, True),
        "max_development_turnover": (0.04, False),
        "development_ir_gap": (0.08, False),
    }
    selection_score = pd.Series(0.0, index=passing.index)
    for column, (weight, higher_is_better) in rank_specs.items():
        selection_score += weight * passing[column].rank(
            method="average",
            pct=True,
            ascending=higher_is_better,
        )
    passing["selection_score"] = selection_score
    pareto_flags = _pareto_flags(passing)

    for local_index, source_index in enumerate(passing_indexes):
        scored[source_index]["selection_score"] = float(passing.iloc[local_index]["selection_score"])
        scored[source_index]["pareto_front"] = bool(pareto_flags[local_index])
    for index, row in enumerate(scored):
        if index not in passing_indexes:
            row["selection_score"] = 0.0
            row["pareto_front"] = False
    return scored


def _pareto_flags(rows: pd.DataFrame) -> list[bool]:
    objectives = [
        "median_development_beta_adjusted_information_ratio",
        "worst_development_beta_adjusted_information_ratio",
        "worst_development_annualized_alpha",
        "worst_development_volatility_matched_excess_return",
        "worst_development_max_drawdown",
    ]
    minimize = ["max_development_turnover", "development_ir_gap"]
    values = rows[objectives + minimize].copy()
    values[minimize] = -values[minimize]
    flags = []
    for index, candidate in values.iterrows():
        dominated = False
        for other_index, other in values.iterrows():
            if other_index == index:
                continue
            if bool((other >= candidate).all()) and bool((other > candidate).any()):
                dominated = True
                break
        flags.append(not dominated)
    return flags


def _passes_constraints(row: dict, constraints: dict) -> bool:
    max_drawdown = float(constraints.get("max_drawdown", -1.0))
    min_trades = int(constraints.get("min_trades", 0))
    max_turnover = float(constraints.get("max_turnover", float("inf")))
    min_positive_folds = int(constraints.get("min_positive_folds", 0))
    min_positive_volatility_matched_folds = int(
        constraints.get("min_positive_volatility_matched_folds", 0)
    )
    min_worst_ir = float(constraints.get("min_worst_beta_adjusted_information_ratio", -float("inf")))
    min_worst_alpha = float(constraints.get("min_worst_annualized_alpha", -float("inf")))
    max_ir_gap = float(constraints.get("max_development_ir_gap", float("inf")))
    return (
        all(float(row.get(f"{split}_max_drawdown", 0.0)) >= max_drawdown for split in DEVELOPMENT_SPLITS)
        and all(int(row.get(f"{split}_trade_count", 0)) >= min_trades for split in DEVELOPMENT_SPLITS)
        and all(float(row.get(f"{split}_turnover", 0.0)) <= max_turnover for split in DEVELOPMENT_SPLITS)
        and int(row.get("positive_development_folds", 0)) >= min_positive_folds
        and int(row.get("positive_volatility_matched_development_folds", 0))
        >= min_positive_volatility_matched_folds
        and float(row.get("worst_development_beta_adjusted_information_ratio", 0.0)) >= min_worst_ir
        and float(row.get("worst_development_annualized_alpha", 0.0)) >= min_worst_alpha
        and float(row.get("development_ir_gap", 0.0)) <= max_ir_gap
    )


def _median_column(frame: pd.DataFrame, name: str) -> float:
    return float(frame[name].median()) if name in frame else 0.0


def build_strategy_params(config: BollingerConfig, params: dict) -> dict:
    base = {
        **asdict(config.strategy),
        **asdict(config.risk),
        "risk_per_trade": config.portfolio.risk_per_trade,
        "max_position_pct": config.portfolio.max_position_pct,
        "min_trade_shares": config.portfolio.min_trade_shares,
    }
    base.update(params)
    return base
