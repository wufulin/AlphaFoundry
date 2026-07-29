from __future__ import annotations

import fcntl
import hashlib
import json
import os
from copy import deepcopy
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from chanback.backtrader_bollinger.approved_factor_strategy import (
    run_approved_factor_backtest,
)
from chanback.backtrader_bollinger.approved_factors import (
    COMMON_WARMUP_BARS,
    REGISTERED_CANDIDATE_IDS,
    compute_approved_factor_frame,
)
from chanback.backtrader_bollinger.config import BollingerConfig
from chanback.backtrader_bollinger.factor_experiment import (
    apply_promotion_gate,
)
from chanback.backtrader_bollinger.factor_preregistration import (
    validate_preregistration_manifest,
)
from chanback.backtrader_bollinger.factors import (
    FROZEN_STAGE_ONE_PARAMS,
    validate_base_params,
)
from chanback.backtrader_bollinger.governance import (
    equity_returns,
    holm_adjusted_p_values,
    paired_moving_block_bootstrap,
)
from chanback.backtrader_bollinger.optimize import (
    build_strategy_params,
    choose_best_candidate,
    score_candidates,
)
from chanback.data.providers import AlpacaProvider


_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_SOURCE_MANIFEST = (
    _PROJECT_ROOT
    / "docs"
    / "research"
    / "tsla_stage5_factor_preregistration.json"
)
_SOURCE_LEDGER_SNAPSHOT = (
    _PROJECT_ROOT
    / "docs"
    / "research"
    / "tsla_stage5_preregistration_ledger_snapshot.jsonl"
)
_SOURCE_BATCH = (
    _PROJECT_ROOT / "docs" / "research" / "tsla_stage4_llm_batch.json"
)
_DEVELOPMENT_LEDGER = (
    _PROJECT_ROOT
    / "outputs"
    / "research_ledger"
    / "backtrader_approved_factor_development.jsonl"
)

_EXECUTION_SOURCE_RELATIVE_PATHS = (
    "pyproject.toml",
    "uv.lock",
    "src/chanback/cli.py",
    "src/chanback/data/providers.py",
    "src/chanback/data/schema.py",
    "src/chanback/backtrader_bollinger/approved_factor_development.py",
    "src/chanback/backtrader_bollinger/approved_factor_strategy.py",
    "src/chanback/backtrader_bollinger/approved_factors.py",
    "src/chanback/backtrader_bollinger/config.py",
    "src/chanback/backtrader_bollinger/factor_experiment.py",
    "src/chanback/backtrader_bollinger/factor_preregistration.py",
    "src/chanback/backtrader_bollinger/factors.py",
    "src/chanback/backtrader_bollinger/governance.py",
    "src/chanback/backtrader_bollinger/hypothesis_discovery.py",
    "src/chanback/backtrader_bollinger/metrics.py",
    "src/chanback/backtrader_bollinger/optimize.py",
    "src/chanback/backtrader_bollinger/strategy.py",
)

EXPECTED_PREREGISTRATION_ID = "0a11f56e9da51d3b9d740594"
DEVELOPMENT_START = pd.Timestamp("2015-01-01", tz="UTC")
VALIDATION_START = pd.Timestamp("2020-01-01", tz="UTC")
DEVELOPMENT_END = pd.Timestamp("2022-01-01", tz="UTC")
DEVELOPMENT_SPLITS = ("train", "validation")

DEVELOPMENT_PROTOCOL = MappingProxyType(
    {
        "schema_version": 1,
        "protocol_version": "stage6-v1",
        "family_id": "tsla_approved_factor_development_v1",
        "source_protocol_version": "stage5-v1",
        "candidate_count": 4,
        "non_control_hypothesis_count": 3,
        "candidate_composition": (
            "control_plus_single_factor_candidates"
        ),
        "interaction_candidates_allowed": False,
        "factor_state_timing": "strictly_lagged_one_bar",
        "factor_state_construction": "full_development_chronology",
        "common_warmup_bars": COMMON_WARMUP_BARS,
        "common_eligibility_rule": "all_approved_factors_ready",
        "selection_splits": ["train", "validation"],
        "development_start": DEVELOPMENT_START.isoformat(),
        "development_end_exclusive": DEVELOPMENT_END.isoformat(),
        "familywise_alpha": 0.10,
        "multiplicity_method": "holm_bonferroni",
        "incremental_test": (
            "paired_moving_block_bootstrap_mean_daily_return"
        ),
        "bootstrap_samples": 2000,
        "bootstrap_block_size": 20,
        "bootstrap_seed": 20260729,
    }
)


def fetch_development_bars(output_path: Path) -> tuple[pd.DataFrame, dict[str, Any]]:
    key_id = os.environ.get("APCA_API_KEY_ID")
    secret = os.environ.get("APCA_API_SECRET_KEY")
    if not key_id or not secret:
        raise ValueError(
            "Alpaca credentials missing: set APCA_API_KEY_ID and "
            "APCA_API_SECRET_KEY"
        )
    provider = AlpacaProvider(
        key_id,
        secret,
        timeframe="1Day",
        adjustment="split",
    )
    raw = provider.fetch_bars(
        "TSLA",
        DEVELOPMENT_START.isoformat(),
        DEVELOPMENT_END.isoformat(),
    )
    bars = _validate_development_frame(raw)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bars.to_parquet(output_path, index=False)
    return read_development_parquet(output_path)


def read_development_parquet(
    input_path: Path,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    input_path = Path(input_path)
    if input_path.suffix.lower() != ".parquet":
        raise ValueError("stage-six input must be a development-only parquet")
    if not input_path.is_file():
        raise ValueError(f"development parquet does not exist: {input_path}")
    parquet = pq.ParquetFile(input_path)
    names = parquet.schema_arrow.names
    metadata_columns = {"symbol", "ts"}
    if not metadata_columns.issubset(names):
        raise ValueError(
            "development parquet is missing symbol or ts"
        )
    ts_index = names.index("ts")
    symbol_index = names.index("symbol")
    row_group_ranges = []
    for index in range(parquet.metadata.num_row_groups):
        row_group = parquet.metadata.row_group(index)
        column = row_group.column(ts_index)
        statistics = column.statistics
        if (
            statistics is None
            or not statistics.has_min_max
            or statistics.min is None
            or statistics.max is None
        ):
            raise ValueError(
                "development parquet requires timestamp statistics "
                "for every row group"
            )
        minimum = _utc_timestamp(statistics.min)
        maximum = _utc_timestamp(statistics.max)
        if minimum < DEVELOPMENT_START or maximum >= DEVELOPMENT_END:
            raise ValueError(
                "development parquet contains or may expose bars outside "
                "2015-01-01 through 2021-12-31"
            )
        symbol_statistics = row_group.column(symbol_index).statistics
        if (
            symbol_statistics is None
            or not symbol_statistics.has_min_max
            or symbol_statistics.min is None
            or symbol_statistics.max is None
            or not symbol_statistics.has_null_count
            or int(symbol_statistics.null_count) != 0
            or _symbol_stat(symbol_statistics.min) != "TSLA"
            or _symbol_stat(symbol_statistics.max) != "TSLA"
        ):
            raise ValueError(
                "development parquet row groups must contain only TSLA"
            )
        row_group_ranges.append(
            {
                "row_group": index,
                "minimum_ts": minimum.isoformat(),
                "maximum_ts": maximum.isoformat(),
                "row_count": row_group.num_rows,
            }
        )
    required = ["symbol", "ts", "open", "high", "low", "close", "volume"]
    missing = sorted(set(required) - set(names))
    if missing:
        raise ValueError(
            f"development parquet is missing columns: {', '.join(missing)}"
        )
    bars = _validate_development_frame(
        pd.read_parquet(input_path, columns=required)
    )
    metadata = {
        "data_source": "alpaca-development-cache",
        "cache_path": str(input_path.resolve()),
        "symbol": "TSLA",
        "input_timeframe": "1Day",
        "target_timeframe": "1D",
        "adjustment": "split",
        "development_start": DEVELOPMENT_START.isoformat(),
        "development_end_exclusive": DEVELOPMENT_END.isoformat(),
        "bar_count": int(len(bars)),
        "row_group_ranges": row_group_ranges,
        "holdout_rows_loaded": 0,
    }
    return bars, metadata


def build_development_manifest(
    bars: pd.DataFrame,
    config: BollingerConfig,
) -> dict[str, Any]:
    source_manifest, source_event, source_batch = _validated_source()
    config_snapshot = _validated_config_snapshot(config, source_manifest)
    protocol = deepcopy(dict(DEVELOPMENT_PROTOCOL))
    _validate_protocol_against_preregistration(
        protocol,
        source_manifest["statistical_protocol"],
    )
    development_fingerprint = _development_data_fingerprint(bars)
    expected_data_fingerprint = source_batch["context_snapshot"][
        "source_research"
    ]["development_data_fingerprint"]
    if development_fingerprint != expected_data_fingerprint:
        raise ValueError(
            "development bars do not match the data fingerprint used by "
            "the approved research lineage"
        )
    source_registration_fingerprint = _stable_hash(source_event)
    candidate_family = deepcopy(source_manifest["candidate_family"])
    protocol_fingerprint = _stable_hash(protocol)
    config_fingerprint = _stable_hash(config_snapshot)
    execution_source_sha256 = _execution_source_sha256()
    identity = {
        "family_id": protocol["family_id"],
        "protocol_fingerprint": protocol_fingerprint,
        "source_preregistration_id": source_manifest["preregistration_id"],
        "source_registration_fingerprint": source_registration_fingerprint,
        "development_data_fingerprint": development_fingerprint,
        "candidate_set_fingerprint": source_manifest[
            "candidate_set_fingerprint"
        ],
        "config_fingerprint": config_fingerprint,
        "execution_source_sha256": execution_source_sha256,
    }
    timestamps = pd.to_datetime(bars["ts"], utc=True, errors="raise")
    manifest = {
        "schema_version": protocol["schema_version"],
        "experiment_id": _stable_hash(identity)[:24],
        "family_id": protocol["family_id"],
        "protocol_version": protocol["protocol_version"],
        "protocol_fingerprint": protocol_fingerprint,
        "source_preregistration_id": source_manifest["preregistration_id"],
        "source_manifest_fingerprint": source_manifest[
            "manifest_fingerprint"
        ],
        "source_registration_fingerprint": source_registration_fingerprint,
        "source_implementation_sha256": source_manifest[
            "implementation_source_sha256"
        ],
        "execution_source_sha256": execution_source_sha256,
        "development_data_fingerprint": development_fingerprint,
        "candidate_set_fingerprint": source_manifest[
            "candidate_set_fingerprint"
        ],
        "config_fingerprint": config_fingerprint,
        "candidate_family": candidate_family,
        "statistical_protocol": protocol,
        "configuration": config_snapshot,
        "split_coverage": _split_coverage(bars),
        "full_data_start": timestamps.min().isoformat(),
        "full_data_end": timestamps.max().isoformat(),
        "full_bar_count": int(len(bars)),
        "execution_boundary": {
            "market_data_scope": "development_only",
            "selection_splits": ["train", "validation"],
            "holdout_splits_locked": ["test", "forward"],
            "validation_uses_prior_train_history_for_warmup": True,
            "trade_and_metric_start_is_split_start": True,
            "holdout_rows_loaded": 0,
        },
        "development_backtest_authorized": True,
        "holdout_access_authorized": False,
        "holdout_accessed": False,
        "statistical_budget_reserved": True,
        "statistical_budget_consumption_rule": "first_registration",
        "llm_used": False,
    }
    validate_development_manifest(manifest, bars, config)
    return manifest


def validate_development_manifest(
    manifest: dict[str, Any],
    bars: pd.DataFrame,
    config: BollingerConfig,
) -> None:
    if (
        manifest.get("source_preregistration_id")
        != EXPECTED_PREREGISTRATION_ID
        or manifest.get("development_backtest_authorized") is not True
        or manifest.get("holdout_access_authorized") is not False
        or manifest.get("holdout_accessed") is not False
        or manifest.get("llm_used") is not False
        or manifest.get("execution_boundary", {}).get(
            "holdout_rows_loaded"
        )
        != 0
    ):
        raise ValueError("stage-six manifest permissions are invalid")
    supplied = deepcopy(manifest)
    expected = _build_manifest_without_recursive_validation(bars, config)
    if supplied != expected:
        raise ValueError(
            "stage-six manifest has drifted from the registered "
            "development experiment"
        )


def register_development_experiment(
    manifest: dict[str, Any],
) -> dict[str, Any]:
    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        _validate_ledger_sequence(events)
        registrations = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("source_preregistration_id")
            == manifest["source_preregistration_id"]
            and event.get("development_data_fingerprint")
            == manifest["development_data_fingerprint"]
        ]
        invalidated_ids = {
            event["experiment_id"]
            for event in events
            if event.get("event_type") == "invalidated"
        }
        active = [
            event
            for event in registrations
            if event["experiment_id"] not in invalidated_ids
        ]
        conflicts = [
            event
            for event in active
            if event.get("experiment_id") != manifest["experiment_id"]
        ]
        if conflicts:
            raise ValueError(
                "the approved family is already locked for this "
                "development dataset"
            )
        prior = [
            event
            for event in active
            if event.get("experiment_id") == manifest["experiment_id"]
        ]
        if prior:
            registration_type = "replication"
            correction_of = ""
        elif registrations:
            registration_type = "correction"
            correction_of = registrations[-1]["experiment_id"]
        else:
            registration_type = "new"
            correction_of = ""
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "registered",
            "event_sequence": len(events) + 1,
            "registered_at": _utc_now(),
            "experiment_id": manifest["experiment_id"],
            "family_id": manifest["family_id"],
            "protocol_version": manifest["protocol_version"],
            "protocol_fingerprint": manifest["protocol_fingerprint"],
            "source_preregistration_id": manifest[
                "source_preregistration_id"
            ],
            "development_data_fingerprint": manifest[
                "development_data_fingerprint"
            ],
            "candidate_set_fingerprint": manifest[
                "candidate_set_fingerprint"
            ],
            "config_fingerprint": manifest["config_fingerprint"],
            "attempt": len(registrations) + 1,
            "registration_type": registration_type,
            "correction_of": correction_of,
            "statistical_budget_consumed": not registrations,
            "candidate_ids": list(REGISTERED_CANDIDATE_IDS),
            "selection_splits": ["train", "validation"],
            "market_data_scope": "development_only",
            "development_backtest_authorized": True,
            "holdout_access_authorized": False,
            "holdout_accessed": False,
            "llm_used": False,
        }

    return _append_ledger_event(_DEVELOPMENT_LEDGER, build_event)


def invalidate_development_experiment(
    experiment_id: str,
    reason_code: str,
) -> dict[str, Any]:
    allowed_reasons = {
        "common_eligibility_metric_window",
        "terra_runtime_boundary",
    }
    if reason_code not in allowed_reasons:
        raise ValueError("unsupported stage-six invalidation reason")

    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        _validate_ledger_sequence(events)
        registrations = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("experiment_id") == experiment_id
        ]
        completions = [
            event
            for event in events
            if event.get("event_type") == "completed"
            and event.get("experiment_id") == experiment_id
        ]
        invalidations = [
            event
            for event in events
            if event.get("event_type") == "invalidated"
            and event.get("experiment_id") == experiment_id
        ]
        if len(registrations) != 1 or len(completions) != 1:
            raise ValueError(
                "only one completed stage-six experiment can be invalidated"
            )
        if invalidations:
            raise ValueError("stage-six experiment is already invalidated")
        return {
            "schema_version": registrations[0]["schema_version"],
            "event_type": "invalidated",
            "event_sequence": len(events) + 1,
            "invalidated_at": _utc_now(),
            "experiment_id": experiment_id,
            "family_id": registrations[0]["family_id"],
            "reason_code": reason_code,
            "statistical_budget_consumed": False,
            "market_data_scope": "development_only",
            "holdout_accessed": False,
            "llm_used": False,
        }

    return _append_ledger_event(_DEVELOPMENT_LEDGER, build_event)


def complete_development_experiment(
    manifest: dict[str, Any],
    selected_candidate: dict[str, Any],
) -> dict[str, Any]:
    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        _validate_ledger_sequence(events)
        registrations = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("experiment_id") == manifest["experiment_id"]
        ]
        if not registrations:
            raise ValueError(
                "development experiment must be registered before completion"
            )
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "completed",
            "event_sequence": len(events) + 1,
            "completed_at": _utc_now(),
            "experiment_id": manifest["experiment_id"],
            "family_id": manifest["family_id"],
            "attempt": len(registrations),
            "rank_winner": selected_candidate["rank_winner"],
            "selected_candidate": selected_candidate[
                "selected_candidate"
            ],
            "promoted": bool(selected_candidate["promoted"]),
            "winner_holm_adjusted_p_value": selected_candidate[
                "multiplicity"
            ]["holm_adjusted_p_value"],
            "winner_reject_incremental_null": bool(
                selected_candidate["multiplicity"][
                    "reject_incremental_null"
                ]
            ),
            "selection_splits": ["train", "validation"],
            "market_data_scope": "development_only",
            "statistical_budget_consumed": bool(
                registrations[-1]["statistical_budget_consumed"]
            ),
            "holdout_accessed": False,
            "holdout_metrics_emitted": False,
            "llm_used": False,
        }

    return _append_ledger_event(_DEVELOPMENT_LEDGER, build_event)


def fail_development_experiment(
    manifest: dict[str, Any],
    error_type: str,
) -> dict[str, Any]:
    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        _validate_ledger_sequence(events)
        registrations = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("experiment_id") == manifest["experiment_id"]
        ]
        if not registrations:
            raise ValueError(
                "development experiment must be registered before failure"
            )
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "failed",
            "event_sequence": len(events) + 1,
            "failed_at": _utc_now(),
            "experiment_id": manifest["experiment_id"],
            "family_id": manifest["family_id"],
            "attempt": len(registrations),
            "error_type": str(error_type),
            "market_data_scope": "development_only",
            "holdout_accessed": False,
            "llm_used": False,
        }

    return _append_ledger_event(_DEVELOPMENT_LEDGER, build_event)


def read_development_ledger() -> list[dict[str, Any]]:
    events = _read_jsonl(_DEVELOPMENT_LEDGER)
    _validate_ledger_sequence(events)
    return events


def run_development_experiment(
    bars: pd.DataFrame,
    config: BollingerConfig,
    manifest: dict[str, Any],
) -> dict[str, Any]:
    validate_development_manifest(manifest, bars, config)
    factor_frame = compute_approved_factor_frame(bars)
    strategy_params = build_strategy_params(
        config,
        dict(FROZEN_STAGE_ONE_PARAMS),
    )
    split_inputs = _development_split_inputs(bars, factor_frame)
    development_rows: list[dict[str, Any]] = []
    split_metric_rows: list[dict[str, Any]] = []
    returns: dict[str, dict[str, pd.Series]] = {}
    artifacts: dict[str, dict[str, Any]] = {}
    candidate_by_id = {
        row["candidate_id"]: row
        for row in manifest["candidate_family"]
    }
    for candidate_id in REGISTERED_CANDIDATE_IDS:
        candidate = candidate_by_id[candidate_id]
        row: dict[str, Any] = {
            "candidate_id": candidate_id,
            "profile_id": candidate_id,
            "hypothesis_id": candidate["hypothesis_id"],
            "behavior_fingerprint": candidate[
                "behavior_fingerprint"
            ],
            "policy_code": candidate["policy_code"],
        }
        returns[candidate_id] = {}
        artifacts[candidate_id] = {}
        for split_name in DEVELOPMENT_SPLITS:
            split = split_inputs[split_name]
            result = run_approved_factor_backtest(
                split["history_bars"],
                split["factor_frame"],
                candidate_id,
                split["trade_start"],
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
            split_metric_rows.append(
                {
                    "candidate_id": candidate_id,
                    "split": split_name,
                    **result.metrics,
                }
            )
            returns[candidate_id][split_name] = equity_returns(
                result.equity_curve
            )
            artifacts[candidate_id][split_name] = result
        development_rows.append(row)

    multiplicity = _evaluate_registered_multiplicity(
        manifest,
        returns,
    )
    evidence_by_candidate = {
        row["candidate_id"]: row
        for row in multiplicity.to_dict(orient="records")
    }
    scored = score_candidates(
        development_rows,
        config.optimization.constraints,
    )
    for row in scored:
        evidence = evidence_by_candidate.get(row["candidate_id"], {})
        row.update(
            {
                "raw_p_value": float(
                    evidence.get("raw_p_value", 1.0)
                ),
                "holm_adjusted_p_value": float(
                    evidence.get("holm_adjusted_p_value", 1.0)
                ),
                "reject_incremental_null": bool(
                    evidence.get("reject_incremental_null", False)
                ),
            }
        )
    ranked = choose_best_candidate(
        scored,
        config.optimization.constraints,
        candidate_label="approved factor",
        identifier="candidate_id",
    )
    baseline = next(
        row for row in scored if row["candidate_id"] == "baseline"
    )
    selected, promoted, reasons = apply_promotion_gate(ranked, baseline)
    winner_evidence = evidence_by_candidate.get(
        ranked["candidate_id"],
        _empty_multiplicity(),
    )
    if promoted and not bool(
        winner_evidence["reject_incremental_null"]
    ):
        selected = baseline
        promoted = False
        reasons = [
            "rank winner failed the preregistered Holm gate "
            f"({winner_evidence['holm_adjusted_p_value']:.6g} > "
            f"{DEVELOPMENT_PROTOCOL['familywise_alpha']:.6g})"
        ]
    selected_id = selected["candidate_id"]
    selected_candidate = {
        "rank_winner": ranked["candidate_id"],
        "selected_candidate": selected_id,
        "promoted": bool(promoted),
        "promotion_reasons": reasons,
        "selection_score": float(selected["selection_score"]),
        "baseline_selection_score": float(
            baseline["selection_score"]
        ),
        "multiplicity": _multiplicity_summary(winner_evidence),
        "candidate": deepcopy(candidate_by_id[selected_id]),
    }
    selected_equity, selected_trades, selected_signals = (
        _selected_artifacts(artifacts[selected_id])
    )
    return {
        "experiment_manifest": manifest,
        "candidate_family": deepcopy(manifest["candidate_family"]),
        "development_results": pd.DataFrame(scored),
        "split_metrics": pd.DataFrame(split_metric_rows),
        "multiplicity_results": multiplicity,
        "selected_candidate": selected_candidate,
        "factor_readiness": _factor_readiness(factor_frame),
        "selected_equity_curve": selected_equity,
        "selected_trades": selected_trades,
        "selected_signals": selected_signals,
    }


def write_development_outputs(
    output_dir: Path,
    payload: dict[str, Any],
    metadata: dict[str, Any],
    registration: dict[str, Any],
    completion: dict[str, Any],
) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(
        output_dir / "experiment_manifest.json",
        payload["experiment_manifest"],
    )
    _write_json(
        output_dir / "candidate_family.json",
        payload["candidate_family"],
    )
    _write_json(
        output_dir / "selected_candidate.json",
        payload["selected_candidate"],
    )
    _write_json(
        output_dir / "factor_readiness.json",
        payload["factor_readiness"],
    )
    _write_json(output_dir / "data_metadata.json", metadata)
    _write_json(
        output_dir / "development_ledger_event.json",
        {
            "registration": registration,
            "completion": completion,
        },
    )
    _write_json(
        output_dir / "development_result_snapshot.json",
        build_development_result_snapshot(payload),
    )
    _write_frame(
        output_dir / "development_results.csv",
        payload["development_results"],
    )
    _write_frame(
        output_dir / "split_metrics.csv",
        payload["split_metrics"],
    )
    _write_frame(
        output_dir / "multiplicity_results.csv",
        payload["multiplicity_results"],
    )
    _write_frame(
        output_dir / "selected_equity_curve.csv",
        payload["selected_equity_curve"],
    )
    _write_frame(
        output_dir / "selected_trades.csv",
        payload["selected_trades"],
    )
    _write_frame(
        output_dir / "selected_signals.csv",
        payload["selected_signals"],
    )
    (output_dir / "report.md").write_text(
        build_development_report(
            payload,
            metadata,
            registration,
            completion,
        ),
        encoding="utf-8",
    )


def build_development_report(
    payload: dict[str, Any],
    metadata: dict[str, Any],
    registration: dict[str, Any],
    completion: dict[str, Any],
) -> str:
    manifest = payload["experiment_manifest"]
    selected = payload["selected_candidate"]
    lines = [
        "# TSLA 已批准因子开发期实验：阶段六",
        "",
        "## 研究边界",
        "",
        "- 仅加载 2015-01-01 至 2021-12-31 的开发期日线。",
        "- 选择样本为 train 与 validation；test 和 forward 仍锁定。",
        "- 四个候选共享 253 根 bar 的因子资格起点。",
        "- 因子状态只使用前一根及更早数据。",
        "- 本阶段没有调用 LLM，也没有生成或调参新因子。",
        "",
        "## 登记",
        "",
        f"- Experiment ID: `{manifest['experiment_id']}`",
        f"- Source preregistration: "
        f"`{manifest['source_preregistration_id']}`",
        f"- Registration: `{registration['registration_type']}`",
        f"- Statistical budget consumed: "
        f"`{registration['statistical_budget_consumed']}`",
        f"- Development data fingerprint: "
        f"`{manifest['development_data_fingerprint']}`",
        f"- Bars loaded: `{metadata['bar_count']}`",
        f"- Holdout rows loaded: `{metadata['holdout_rows_loaded']}`",
        "",
        "## 开发期选择",
        "",
        f"- Rank winner: `{selected['rank_winner']}`",
        f"- Frozen selection: `{selected['selected_candidate']}`",
        f"- Promoted over baseline: `{selected['promoted']}`",
        f"- Winner Holm adjusted p-value: "
        f"`{selected['multiplicity']['holm_adjusted_p_value']:.6g}`",
        f"- Reject incremental null: "
        f"`{selected['multiplicity']['reject_incremental_null']}`",
        "",
        "## 决策原因",
        "",
    ]
    lines.extend(
        f"- {reason}" for reason in selected["promotion_reasons"]
    )
    lines.extend(
        [
            "",
            "## 下一门槛",
            "",
            "当前结果只冻结开发期赢家。任何 test 或 forward 访问，",
            "都需要新的阶段指令与独立留出集协议；本阶段完成事件明确记录",
            f"`holdout_accessed={completion['holdout_accessed']}`。",
        ]
    )
    return "\n".join(lines) + "\n"


def build_development_result_snapshot(
    payload: dict[str, Any],
) -> dict[str, Any]:
    manifest = payload["experiment_manifest"]
    selected = payload["selected_candidate"]
    split_metrics = payload["split_metrics"].copy()
    metric_names = [
        "total_return",
        "annualized_return",
        "sharpe",
        "max_drawdown",
        "trade_count",
        "turnover",
        "annualized_alpha",
        "beta_adjusted_information_ratio",
        "volatility_matched_excess_return",
    ]
    columns = [
        "candidate_id",
        "split",
        *[name for name in metric_names if name in split_metrics],
    ]
    return {
        "schema_version": 1,
        "stage": 6,
        "experiment_id": manifest["experiment_id"],
        "source_preregistration_id": manifest[
            "source_preregistration_id"
        ],
        "development_data_fingerprint": manifest[
            "development_data_fingerprint"
        ],
        "candidate_set_fingerprint": manifest[
            "candidate_set_fingerprint"
        ],
        "protocol_fingerprint": manifest["protocol_fingerprint"],
        "config_fingerprint": manifest["config_fingerprint"],
        "selection_splits": ["train", "validation"],
        "holdout_accessed": False,
        "holdout_metrics_emitted": False,
        "selected_candidate": deepcopy(selected),
        "split_metrics": _jsonable_records(split_metrics[columns]),
        "multiplicity_results": _jsonable_records(
            payload["multiplicity_results"]
        ),
        "factor_readiness": deepcopy(payload["factor_readiness"]),
    }


def _build_manifest_without_recursive_validation(
    bars: pd.DataFrame,
    config: BollingerConfig,
) -> dict[str, Any]:
    source_manifest, source_event, source_batch = _validated_source()
    config_snapshot = _validated_config_snapshot(config, source_manifest)
    protocol = deepcopy(dict(DEVELOPMENT_PROTOCOL))
    _validate_protocol_against_preregistration(
        protocol,
        source_manifest["statistical_protocol"],
    )
    development_fingerprint = _development_data_fingerprint(bars)
    expected = source_batch["context_snapshot"]["source_research"][
        "development_data_fingerprint"
    ]
    if development_fingerprint != expected:
        raise ValueError(
            "development bars do not match the data fingerprint used by "
            "the approved research lineage"
        )
    candidate_family = deepcopy(source_manifest["candidate_family"])
    protocol_fingerprint = _stable_hash(protocol)
    config_fingerprint = _stable_hash(config_snapshot)
    source_registration_fingerprint = _stable_hash(source_event)
    execution_source_sha256 = _execution_source_sha256()
    identity = {
        "family_id": protocol["family_id"],
        "protocol_fingerprint": protocol_fingerprint,
        "source_preregistration_id": source_manifest["preregistration_id"],
        "source_registration_fingerprint": source_registration_fingerprint,
        "development_data_fingerprint": development_fingerprint,
        "candidate_set_fingerprint": source_manifest[
            "candidate_set_fingerprint"
        ],
        "config_fingerprint": config_fingerprint,
        "execution_source_sha256": execution_source_sha256,
    }
    timestamps = pd.to_datetime(bars["ts"], utc=True, errors="raise")
    return {
        "schema_version": protocol["schema_version"],
        "experiment_id": _stable_hash(identity)[:24],
        "family_id": protocol["family_id"],
        "protocol_version": protocol["protocol_version"],
        "protocol_fingerprint": protocol_fingerprint,
        "source_preregistration_id": source_manifest["preregistration_id"],
        "source_manifest_fingerprint": source_manifest[
            "manifest_fingerprint"
        ],
        "source_registration_fingerprint": source_registration_fingerprint,
        "source_implementation_sha256": source_manifest[
            "implementation_source_sha256"
        ],
        "execution_source_sha256": execution_source_sha256,
        "development_data_fingerprint": development_fingerprint,
        "candidate_set_fingerprint": source_manifest[
            "candidate_set_fingerprint"
        ],
        "config_fingerprint": config_fingerprint,
        "candidate_family": candidate_family,
        "statistical_protocol": protocol,
        "configuration": config_snapshot,
        "split_coverage": _split_coverage(bars),
        "full_data_start": timestamps.min().isoformat(),
        "full_data_end": timestamps.max().isoformat(),
        "full_bar_count": int(len(bars)),
        "execution_boundary": {
            "market_data_scope": "development_only",
            "selection_splits": ["train", "validation"],
            "holdout_splits_locked": ["test", "forward"],
            "validation_uses_prior_train_history_for_warmup": True,
            "trade_and_metric_start_is_split_start": True,
            "holdout_rows_loaded": 0,
        },
        "development_backtest_authorized": True,
        "holdout_access_authorized": False,
        "holdout_accessed": False,
        "statistical_budget_reserved": True,
        "statistical_budget_consumption_rule": "first_registration",
        "llm_used": False,
    }


def _validated_source(
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    source_manifest = _read_json_object(_SOURCE_MANIFEST)
    validate_preregistration_manifest(source_manifest)
    if (
        source_manifest["preregistration_id"]
        != EXPECTED_PREREGISTRATION_ID
        or source_manifest["statistical_budget_reserved"] is not True
        or source_manifest["statistical_budget_consumed"] is not False
        or source_manifest["development_backtest_authorized"] is not False
        or source_manifest["holdout_access_authorized"] is not False
    ):
        raise ValueError("stage-six source preregistration is invalid")
    events = _read_jsonl(_SOURCE_LEDGER_SNAPSHOT)
    if len(events) != 1:
        raise ValueError(
            "stage-six requires exactly one source preregistration event"
        )
    event = events[0]
    if (
        event.get("event_type")
        != "approved_factor_family_preregistered"
        or event.get("preregistration_id")
        != source_manifest["preregistration_id"]
        or event.get("registration_type") != "new"
        or event.get("preregistration_budget_consumed") is not True
        or event.get("candidate_ids")
        != list(REGISTERED_CANDIDATE_IDS)
        or event.get("implementation_source_sha256")
        != source_manifest["implementation_source_sha256"]
        or event.get("candidate_set_fingerprint")
        != source_manifest["candidate_set_fingerprint"]
        or event.get("development_backtest_authorized") is not False
        or event.get("holdout_access_authorized") is not False
        or event.get("statistical_budget_reserved") is not True
        or event.get("statistical_budget_consumed") is not False
    ):
        raise ValueError(
            "stage-six source preregistration event does not match manifest"
        )
    source_batch = _read_json_object(_SOURCE_BATCH)
    return source_manifest, event, source_batch


def _validated_config_snapshot(
    config: BollingerConfig,
    source_manifest: dict[str, Any],
) -> dict[str, Any]:
    validate_base_params(config.factor_experiments.base_params)
    snapshot = {
        "symbol": config.symbol,
        "target_timeframe": config.data.target_timeframe,
        "portfolio": asdict(config.portfolio),
        "costs": asdict(config.costs),
        "strategy": asdict(config.strategy),
        "risk": asdict(config.risk),
        "constraints": config.optimization.constraints,
        "base_params": config.factor_experiments.base_params,
        "selection_splits": ["train", "validation"],
    }
    if (
        config.symbol != "TSLA"
        or config.data.target_timeframe != "1D"
        or _stable_hash(snapshot)
        != source_manifest["source_stage3_config_fingerprint"]
    ):
        raise ValueError(
            "stage-six configuration must exactly match the frozen "
            "stage-three baseline"
        )
    return json.loads(
        json.dumps(snapshot, sort_keys=True, ensure_ascii=True)
    )


def _validate_protocol_against_preregistration(
    protocol: dict[str, Any],
    preregistered: dict[str, Any],
) -> None:
    keys = (
        "candidate_count",
        "non_control_hypothesis_count",
        "candidate_composition",
        "interaction_candidates_allowed",
        "factor_state_timing",
        "common_warmup_bars",
        "common_eligibility_rule",
        "selection_splits",
        "familywise_alpha",
        "multiplicity_method",
        "incremental_test",
        "bootstrap_samples",
        "bootstrap_block_size",
        "bootstrap_seed",
    )
    drift = [
        key
        for key in keys
        if protocol.get(key) != preregistered.get(key)
    ]
    if drift:
        raise ValueError(
            "stage-six protocol drifted from preregistration: "
            + ", ".join(drift)
        )


def _validate_development_frame(frame: pd.DataFrame) -> pd.DataFrame:
    required = {"symbol", "ts", "open", "high", "low", "close", "volume"}
    missing = sorted(required - set(frame.columns))
    if missing:
        raise ValueError(
            f"development bars require columns: {', '.join(missing)}"
        )
    symbols = frame["symbol"]
    if symbols.isna().any() or set(symbols.astype(str)) != {"TSLA"}:
        raise ValueError(
            "stage-six development bars must contain only TSLA"
        )
    work = frame.loc[
        :, ["symbol", "ts", "open", "high", "low", "close", "volume"]
    ].copy()
    work["symbol"] = "TSLA"
    work["ts"] = pd.to_datetime(work["ts"], utc=True, errors="raise")
    for column in ("open", "high", "low", "close", "volume"):
        work[column] = pd.to_numeric(work[column], errors="raise").astype(
            float
        )
    work = work.sort_values("ts", kind="stable").reset_index(drop=True)
    if work.empty:
        raise ValueError("development bars are empty")
    if (
        work["ts"].min() < DEVELOPMENT_START
        or work["ts"].max() >= DEVELOPMENT_END
    ):
        raise ValueError(
            "development bars must remain before 2022-01-01"
        )
    if work["ts"].duplicated().any():
        raise ValueError("development bars contain duplicate timestamps")
    numbers = work[["open", "high", "low", "close", "volume"]].to_numpy()
    if not np.isfinite(numbers).all():
        raise ValueError("development bars contain non-finite OHLCV values")
    if (
        (work[["open", "high", "low", "close"]] <= 0).any().any()
        or (work["volume"] < 0).any()
        or (work["high"] < work[["open", "close", "low"]].max(axis=1)).any()
        or (work["low"] > work[["open", "close", "high"]].min(axis=1)).any()
    ):
        raise ValueError("development bars contain invalid OHLCV values")
    sessions = work["ts"].dt.tz_convert("America/New_York").dt.date
    if sessions.duplicated().any():
        raise ValueError("stage-six input must contain one daily bar per session")
    coverage = _split_coverage(work)
    if any(row["bar_count"] < 400 for row in coverage):
        raise ValueError(
            "development bars do not adequately cover train and validation"
        )
    return work


def _development_split_inputs(
    bars: pd.DataFrame,
    factors: pd.DataFrame,
) -> dict[str, dict[str, Any]]:
    timestamps = pd.to_datetime(bars["ts"], utc=True, errors="raise")
    train_mask = timestamps < VALIDATION_START
    return {
        "train": {
            "history_bars": bars.loc[train_mask].reset_index(drop=True),
            "factor_frame": factors.loc[train_mask].reset_index(drop=True),
            "trade_start": DEVELOPMENT_START.date().isoformat(),
        },
        "validation": {
            "history_bars": bars.reset_index(drop=True),
            "factor_frame": factors.reset_index(drop=True),
            "trade_start": VALIDATION_START.date().isoformat(),
        },
    }


def _evaluate_registered_multiplicity(
    manifest: dict[str, Any],
    returns: dict[str, dict[str, pd.Series]],
) -> pd.DataFrame:
    protocol = manifest["statistical_protocol"]
    baseline = _concatenate_returns(returns["baseline"])
    raw = {}
    for candidate_id in REGISTERED_CANDIDATE_IDS:
        if candidate_id == "baseline":
            continue
        raw[candidate_id] = paired_moving_block_bootstrap(
            _concatenate_returns(returns[candidate_id]),
            baseline,
            samples=int(protocol["bootstrap_samples"]),
            block_size=int(protocol["bootstrap_block_size"]),
            seed=int(protocol["bootstrap_seed"]),
        )
    adjusted = holm_adjusted_p_values(
        {
            candidate_id: result.raw_p_value
            for candidate_id, result in raw.items()
        }
    )
    candidate_by_id = {
        row["candidate_id"]: row
        for row in manifest["candidate_family"]
    }
    alpha = float(protocol["familywise_alpha"])
    rows = []
    for candidate_id in sorted(raw):
        result = raw[candidate_id]
        candidate = candidate_by_id[candidate_id]
        rows.append(
            {
                "candidate_id": candidate_id,
                "hypothesis_id": candidate["hypothesis_id"],
                "behavior_fingerprint": candidate[
                    "behavior_fingerprint"
                ],
                "raw_p_value": float(result.raw_p_value),
                "holm_adjusted_p_value": float(adjusted[candidate_id]),
                "familywise_alpha": alpha,
                "reject_incremental_null": bool(
                    adjusted[candidate_id] <= alpha
                ),
                "observed_mean_daily_increment": float(
                    result.observed_mean_daily_increment
                ),
                "observation_count": int(result.observation_count),
            }
        )
    return pd.DataFrame(rows)


def _selected_artifacts(
    by_split: dict[str, Any],
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    equity_frames = []
    trades = []
    signals = []
    for split_name in DEVELOPMENT_SPLITS:
        result = by_split[split_name]
        equity = result.equity_curve.copy()
        equity.insert(0, "split", split_name)
        equity_frames.append(equity)
        trades.extend(
            {"split": split_name, **row} for row in result.trades
        )
        signals.extend(
            {"split": split_name, **row} for row in result.signals
        )
    return (
        pd.concat(equity_frames, ignore_index=True),
        pd.DataFrame(trades),
        pd.DataFrame(signals),
    )


def _factor_readiness(factors: pd.DataFrame) -> dict[str, Any]:
    ready = factors[factors["all_factors_ready"]].copy()
    timestamps = pd.to_datetime(factors["ts"], utc=True)
    ready_timestamps = pd.to_datetime(ready["ts"], utc=True)
    rows = []
    for split_name, start, end in (
        ("train", DEVELOPMENT_START, VALIDATION_START),
        ("validation", VALIDATION_START, DEVELOPMENT_END),
    ):
        mask = (timestamps >= start) & (timestamps < end)
        ready_mask = (
            (ready_timestamps >= start) & (ready_timestamps < end)
        )
        split_ready = ready.loc[ready_mask]
        rows.append(
            {
                "split": split_name,
                "bar_count": int(mask.sum()),
                "eligible_bar_count": int(ready_mask.sum()),
                "first_eligible_ts": (
                    pd.Timestamp(split_ready.iloc[0]["ts"]).isoformat()
                    if not split_ready.empty
                    else ""
                ),
            }
        )
    return {
        "common_warmup_bars": COMMON_WARMUP_BARS,
        "common_eligibility_rule": "all_approved_factors_ready",
        "splits": rows,
    }


def _split_coverage(bars: pd.DataFrame) -> list[dict[str, Any]]:
    timestamps = pd.to_datetime(bars["ts"], utc=True, errors="raise")
    rows = []
    for name, start, end in (
        ("train", DEVELOPMENT_START, VALIDATION_START),
        ("validation", VALIDATION_START, DEVELOPMENT_END),
    ):
        split = timestamps[(timestamps >= start) & (timestamps < end)]
        rows.append(
            {
                "split": name,
                "registered_start": start.isoformat(),
                "registered_end_exclusive": end.isoformat(),
                "observed_start": (
                    split.min().isoformat() if not split.empty else ""
                ),
                "observed_end": (
                    split.max().isoformat() if not split.empty else ""
                ),
                "bar_count": int(len(split)),
            }
        )
    return rows


def _development_data_fingerprint(bars: pd.DataFrame) -> str:
    frames = []
    timestamps = pd.to_datetime(bars["ts"], utc=True, errors="raise")
    for name, start, end in (
        ("train", DEVELOPMENT_START, VALIDATION_START),
        ("validation", VALIDATION_START, DEVELOPMENT_END),
    ):
        frame = bars.loc[
            (timestamps >= start) & (timestamps < end)
        ].copy()
        frame.insert(0, "development_split", name)
        frames.append(frame)
    work = pd.concat(frames, ignore_index=True)
    columns = [
        "development_split",
        "symbol",
        "ts",
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]
    work = work[columns].copy()
    work["development_split"] = work["development_split"].astype("string")
    work["symbol"] = work["symbol"].astype("string")
    work["ts"] = pd.to_datetime(
        work["ts"], utc=True, errors="raise"
    ).astype("int64")
    for column in ("open", "high", "low", "close", "volume"):
        work[column] = pd.to_numeric(
            work[column], errors="raise"
        ).astype("float64")
    work = work.sort_values(
        columns,
        kind="mergesort",
        na_position="last",
    ).reset_index(drop=True)
    hashed = pd.util.hash_pandas_object(
        work,
        index=False,
    ).to_numpy(dtype="uint64")
    digest = hashlib.sha256()
    digest.update(
        json.dumps(
            columns,
            separators=(",", ":"),
            ensure_ascii=True,
        ).encode("utf-8")
    )
    digest.update(hashed.tobytes())
    return digest.hexdigest()


def _execution_source_sha256() -> str:
    digest = hashlib.sha256()
    for relative_path in _EXECUTION_SOURCE_RELATIVE_PATHS:
        path = _PROJECT_ROOT / relative_path
        digest.update(relative_path.encode("ascii"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _concatenate_returns(
    split_returns: dict[str, pd.Series],
) -> pd.Series:
    parts = [
        split_returns[name]
        for name in DEVELOPMENT_SPLITS
        if not split_returns[name].empty
    ]
    return (
        pd.concat(parts).sort_index()
        if parts
        else pd.Series(dtype=float)
    )


def _multiplicity_summary(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "raw_p_value": float(row["raw_p_value"]),
        "holm_adjusted_p_value": float(row["holm_adjusted_p_value"]),
        "familywise_alpha": float(row["familywise_alpha"]),
        "reject_incremental_null": bool(
            row["reject_incremental_null"]
        ),
        "observed_mean_daily_increment": float(
            row["observed_mean_daily_increment"]
        ),
        "observation_count": int(row["observation_count"]),
    }


def _empty_multiplicity() -> dict[str, Any]:
    return {
        "raw_p_value": 1.0,
        "holm_adjusted_p_value": 1.0,
        "familywise_alpha": float(
            DEVELOPMENT_PROTOCOL["familywise_alpha"]
        ),
        "reject_incremental_null": False,
        "observed_mean_daily_increment": 0.0,
        "observation_count": 0,
    }


def _append_ledger_event(
    path: Path,
    build_event: Callable[[list[dict[str, Any]]], dict[str, Any]],
) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            events = _parse_jsonl(handle.read())
            event = build_event(events)
            handle.seek(0, os.SEEK_END)
            handle.write(
                json.dumps(event, sort_keys=True, ensure_ascii=False)
                + "\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
            return event
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _validate_ledger_sequence(events: list[dict[str, Any]]) -> None:
    for expected, event in enumerate(events, start=1):
        if event.get("event_sequence") != expected:
            raise ValueError("stage-six ledger sequence is invalid")
        if event.get("holdout_accessed") is not False:
            raise ValueError(
                "stage-six ledger contains an invalid holdout access flag"
            )


def _read_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"expected JSON object: {path}")
    return value


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return _parse_jsonl(path.read_text(encoding="utf-8"))


def _parse_jsonl(raw: str) -> list[dict[str, Any]]:
    events = []
    for line_number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(
                f"invalid stage-six ledger JSON on line {line_number}"
            ) from exc
        if not isinstance(event, dict):
            raise ValueError(
                f"invalid stage-six ledger event on line {line_number}"
            )
        events.append(event)
    return events


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(
            value,
            indent=2,
            sort_keys=True,
            ensure_ascii=False,
            default=_json_default,
        )
        + "\n",
        encoding="utf-8",
    )


def _write_frame(path: Path, frame: pd.DataFrame) -> None:
    frame.to_csv(path, index=False)


def _jsonable_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return json.loads(
        frame.to_json(orient="records", date_format="iso")
    )


def _json_default(value: Any) -> Any:
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, (pd.Timestamp, datetime)):
        return value.isoformat()
    raise TypeError(f"value is not JSON serializable: {type(value)!r}")


def _stable_hash(value: Any) -> str:
    raw = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        default=_json_default,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _utc_timestamp(value: Any) -> pd.Timestamp:
    timestamp = pd.Timestamp(value)
    if timestamp.tzinfo is None:
        return timestamp.tz_localize("UTC")
    return timestamp.tz_convert("UTC")


def _symbol_stat(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
