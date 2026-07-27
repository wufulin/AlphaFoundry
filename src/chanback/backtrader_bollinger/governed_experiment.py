from __future__ import annotations

import json
from typing import Any

import pandas as pd

from chanback.backtrader_bollinger.config import BollingerConfig
from chanback.backtrader_bollinger.factor_experiment import (
    COMPARISON_METRICS,
    apply_promotion_gate,
)
from chanback.backtrader_bollinger.factors import (
    FactorProfile,
    factor_library_rows,
    resolve_factor_profiles,
    validate_base_params,
)
from chanback.backtrader_bollinger.governance import (
    GOVERNANCE_PROTOCOL,
    build_experiment_manifest,
    equity_returns,
    evaluate_multiplicity,
    profile_behavior_fingerprint,
    profile_hypothesis_id,
    validate_search_budget,
)
from chanback.backtrader_bollinger.optimize import (
    build_cost_sensitivity,
    build_strategy_params,
    choose_best_candidate,
    score_candidates,
    split_bars,
)
from chanback.backtrader_bollinger.runner import run_single_backtest


def run_governed_factor_research_pipeline(
    bars: pd.DataFrame,
    config: BollingerConfig,
    metadata: dict[str, Any],
    data_quality: Any,
    manifest: dict[str, Any] | None = None,
) -> dict[str, Any]:
    active_manifest = manifest or build_experiment_manifest(bars, config)
    experiment = run_governed_factor_experiment(bars, config)
    selected_params = experiment["selected_params"]
    main = run_single_backtest(
        bars,
        build_strategy_params(config, selected_params),
        config.portfolio.initial_cash,
        config.costs.commission_per_share,
        config.costs.minimum_commission,
        config.costs.slippage_bps,
    )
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
            "selection_splits": ["train", "validation"],
            "holdout_splits": ["test", "forward"],
            "experiment_type": "governed_factor_whitelist",
            "governance_protocol": GOVERNANCE_PROTOCOL["protocol_version"],
            "experiment_id": active_manifest["experiment_id"],
            "llm_used": False,
            "bollinger_parameters": "frozen_stage_one",
        },
        "data_quality": [data_quality.to_dict()],
        "experiment_manifest": active_manifest,
        "factor_library": factor_library_rows(config.factor_experiments.profiles),
        "search_budget": experiment["search_budget"],
        "multiplicity_results": experiment["multiplicity_results"],
        "best_factor_profile": experiment["best_factor_profile"],
        "factor_development_results": experiment["development_results"],
        "selected_split_metrics": experiment["selected_split_metrics"],
        "baseline_split_metrics": experiment["baseline_split_metrics"],
        "incremental_split_metrics": experiment["incremental_split_metrics"],
        "cost_sensitivity": experiment["cost_sensitivity"],
        "equity_curve": main.equity_curve,
        "trades": main.trades,
        "signals": main.signals,
    }


def run_governed_factor_experiment(
    bars: pd.DataFrame,
    config: BollingerConfig,
) -> dict[str, Any]:
    factor_config = config.factor_experiments
    if not factor_config.enabled:
        raise ValueError("factor_experiments.enabled must be true")
    validate_base_params(factor_config.base_params)
    profiles = resolve_factor_profiles(factor_config.profiles)
    search_budget = validate_search_budget(profiles)

    splits = split_bars(bars)
    development_rows, development_returns = _run_development_candidates(
        splits, config, profiles
    )
    multiplicity = evaluate_multiplicity(profiles, development_returns)
    multiplicity_by_profile = {
        row["profile_id"]: row for row in multiplicity.to_dict(orient="records")
    }
    scored_rows = score_candidates(development_rows, config.optimization.constraints)
    for row in scored_rows:
        evidence = multiplicity_by_profile.get(row["profile_id"], {})
        row.update(
            {
                "raw_p_value": float(evidence.get("raw_p_value", 1.0)),
                "holm_adjusted_p_value": float(
                    evidence.get("holm_adjusted_p_value", 1.0)
                ),
                "reject_incremental_null": bool(
                    evidence.get("reject_incremental_null", False)
                ),
            }
        )

    ranked_best = choose_best_candidate(
        scored_rows,
        config.optimization.constraints,
        candidate_label="factor",
        identifier="profile_id",
    )
    baseline = next(row for row in scored_rows if row["profile_id"] == "baseline")
    selected, promoted, reasons = apply_governed_promotion_gate(
        ranked_best,
        baseline,
        multiplicity_by_profile.get(ranked_best["profile_id"]),
    )
    selected_profile = next(
        profile for profile in profiles if profile.profile_id == selected["profile_id"]
    )
    selected_params = _profile_params(config, selected_profile)
    effective_params = build_strategy_params(config, selected_params)
    baseline_profile = next(
        profile for profile in profiles if profile.profile_id == "baseline"
    )
    baseline_params = _profile_params(config, baseline_profile)

    selected_split_metrics = _run_split_metrics(splits, config, selected_params)
    baseline_split_metrics = _run_split_metrics(splits, config, baseline_params)
    incremental = _incremental_metrics(
        selected_split_metrics, baseline_split_metrics
    )
    winner_multiplicity = _multiplicity_summary(
        multiplicity_by_profile.get(ranked_best["profile_id"])
    )
    return {
        "best_factor_profile": {
            **selected_profile.to_dict(),
            "hypothesis_id": profile_hypothesis_id(selected_profile),
            "behavior_fingerprint": profile_behavior_fingerprint(selected_profile),
            "rank_winner": ranked_best["profile_id"],
            "selected_profile": selected_profile.profile_id,
            "promoted": promoted,
            "promotion_reasons": reasons,
            "selection_score": selected["selection_score"],
            "baseline_selection_score": baseline["selection_score"],
            "multiplicity": winner_multiplicity,
            "frozen_base_params": dict(factor_config.base_params),
            "effective_factor_controls": {
                "allow_short": effective_params["allow_short"],
                "volume_confirmation": effective_params["volume_confirmation"],
                "volume_zscore_threshold": effective_params[
                    "volume_zscore_threshold"
                ],
                "volume_winsorize_quantile": effective_params[
                    "volume_winsorize_quantile"
                ],
                "trend_filter": effective_params["trend_filter"],
                "trend_period": effective_params["trend_period"],
                "trend_slope_lookback": effective_params[
                    "trend_slope_lookback"
                ],
            },
        },
        "selected_params": selected_params,
        "search_budget": search_budget,
        "multiplicity_results": multiplicity,
        "development_results": pd.DataFrame(scored_rows),
        "selected_split_metrics": selected_split_metrics,
        "baseline_split_metrics": baseline_split_metrics,
        "incremental_split_metrics": incremental,
        "cost_sensitivity": build_cost_sensitivity(bars, config, selected_params),
    }


def apply_governed_promotion_gate(
    ranked_best: dict[str, Any],
    baseline: dict[str, Any],
    multiplicity: dict[str, Any] | None,
) -> tuple[dict[str, Any], bool, list[str]]:
    selected, promoted, reasons = apply_promotion_gate(ranked_best, baseline)
    if not promoted:
        return selected, promoted, reasons
    if not multiplicity or not bool(multiplicity.get("reject_incremental_null", False)):
        adjusted = float((multiplicity or {}).get("holm_adjusted_p_value", 1.0))
        alpha = float(GOVERNANCE_PROTOCOL["familywise_alpha"])
        return (
            baseline,
            False,
            [
                "rank winner failed the predeclared Holm multiplicity gate "
                f"({adjusted:.6g} > {alpha:.6g})"
            ],
        )
    return (
        selected,
        True,
        [
            "rank winner passed the incremental development gates and "
            "the predeclared Holm multiplicity gate"
        ],
    )


def _run_development_candidates(
    splits: dict[str, pd.DataFrame],
    config: BollingerConfig,
    profiles: list[FactorProfile],
) -> tuple[list[dict[str, Any]], dict[str, dict[str, pd.Series]]]:
    rows = []
    development_returns: dict[str, dict[str, pd.Series]] = {}
    for profile in profiles:
        params = _profile_params(config, profile)
        strategy_params = build_strategy_params(config, params)
        row: dict[str, Any] = {
            "candidate_id": profile.profile_id,
            "profile_id": profile.profile_id,
            "hypothesis_id": profile_hypothesis_id(profile),
            "behavior_fingerprint": profile_behavior_fingerprint(profile),
            "dimension": profile.dimension,
            "hypothesis": profile.hypothesis,
            "falsification": profile.falsification,
            "overrides": json.dumps(profile.params, sort_keys=True),
            "allow_short": strategy_params["allow_short"],
            "volume_confirmation": strategy_params["volume_confirmation"],
            "volume_zscore_threshold": strategy_params["volume_zscore_threshold"],
            "trend_filter": strategy_params["trend_filter"],
        }
        development_returns[profile.profile_id] = {}
        for split_name in ("train", "validation"):
            result = run_single_backtest(
                splits[split_name],
                strategy_params,
                config.portfolio.initial_cash,
                config.costs.commission_per_share,
                config.costs.minimum_commission,
                config.costs.slippage_bps,
            )
            row.update(
                {
                    f"{split_name}_{key}": value
                    for key, value in result.metrics.items()
                }
            )
            development_returns[profile.profile_id][split_name] = equity_returns(
                result.equity_curve
            )
        rows.append(row)
    return rows, development_returns


def _profile_params(config: BollingerConfig, profile: FactorProfile) -> dict[str, Any]:
    params = dict(config.factor_experiments.base_params)
    params.update(profile.params)
    return params


def _run_split_metrics(
    splits: dict[str, pd.DataFrame],
    config: BollingerConfig,
    params: dict[str, Any],
) -> pd.DataFrame:
    rows = []
    for split_name, split_frame in splits.items():
        result = run_single_backtest(
            split_frame,
            build_strategy_params(config, params),
            config.portfolio.initial_cash,
            config.costs.commission_per_share,
            config.costs.minimum_commission,
            config.costs.slippage_bps,
        )
        rows.append({"split": split_name, **result.metrics})
    return pd.DataFrame(rows)


def _incremental_metrics(
    selected: pd.DataFrame,
    baseline: pd.DataFrame,
) -> pd.DataFrame:
    selected_by_split = selected.set_index("split")
    baseline_by_split = baseline.set_index("split")
    rows = []
    for split_name in selected_by_split.index:
        row: dict[str, Any] = {"split": split_name}
        for metric in COMPARISON_METRICS:
            selected_value = float(
                selected_by_split.loc[split_name].get(metric, 0.0)
            )
            baseline_value = float(
                baseline_by_split.loc[split_name].get(metric, 0.0)
            )
            row[f"selected_{metric}"] = selected_value
            row[f"baseline_{metric}"] = baseline_value
            row[f"delta_{metric}"] = selected_value - baseline_value
        rows.append(row)
    return pd.DataFrame(rows)


def _multiplicity_summary(row: dict[str, Any] | None) -> dict[str, Any]:
    if not row:
        return {
            "raw_p_value": 1.0,
            "holm_adjusted_p_value": 1.0,
            "familywise_alpha": float(GOVERNANCE_PROTOCOL["familywise_alpha"]),
            "reject_incremental_null": False,
        }
    return {
        "raw_p_value": float(row["raw_p_value"]),
        "holm_adjusted_p_value": float(row["holm_adjusted_p_value"]),
        "familywise_alpha": float(row["familywise_alpha"]),
        "reject_incremental_null": bool(row["reject_incremental_null"]),
        "observed_mean_daily_increment": float(
            row["observed_mean_daily_increment"]
        ),
        "observation_count": int(row["observation_count"]),
    }
