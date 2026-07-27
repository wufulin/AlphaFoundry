from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable

import numpy as np
import pandas as pd

from chanback.backtrader_bollinger.config import BollingerConfig
from chanback.backtrader_bollinger.factors import (
    FactorProfile,
    resolve_factor_profiles,
    validate_base_params,
)
from chanback.backtrader_bollinger.optimize import split_bars

GOVERNANCE_PROTOCOL = MappingProxyType(
    {
        "schema_version": 1,
        "protocol_version": "stage3-v1",
        "family_id": "tsla_bollinger_structural_factors_v1",
        "max_candidates": 7,
        "max_non_control_hypotheses": 5,
        "max_variants_per_hypothesis": 2,
        "familywise_alpha": 0.10,
        "bootstrap_samples": 2000,
        "bootstrap_block_size": 20,
        "bootstrap_seed": 20260728,
        "multiplicity_method": "holm_bonferroni",
        "incremental_test": "paired_moving_block_bootstrap_mean_daily_return",
    }
)
REGISTERED_PROFILE_IDS = (
    "baseline",
    "long_only",
    "short_trend_gate",
    "directional_trend_gate",
    "volume_off",
    "volume_zscore_0",
    "volume_zscore_05",
)
HYPOTHESIS_ID_BY_PROFILE = MappingProxyType(
    {
        "baseline": "control",
        "long_only": "direction_long_only",
        "short_trend_gate": "direction_short_trend",
        "directional_trend_gate": "trend_directional",
        "volume_off": "volume_filter_removal",
        "volume_zscore_0": "volume_surprise",
        "volume_zscore_05": "volume_surprise",
    }
)


@dataclass(frozen=True)
class BootstrapResult:
    raw_p_value: float
    observed_mean_daily_increment: float
    observation_count: int


def build_experiment_manifest(bars: pd.DataFrame, config: BollingerConfig) -> dict[str, Any]:
    validate_base_params(config.factor_experiments.base_params)
    profiles = resolve_factor_profiles(config.factor_experiments.profiles)
    budget = validate_search_budget(profiles)
    development_fingerprint = _development_data_fingerprint(bars)
    protocol_fingerprint = _stable_hash(dict(GOVERNANCE_PROTOCOL))
    candidate_rows = [
        {
            "profile_id": profile.profile_id,
            "hypothesis_id": profile_hypothesis_id(profile),
            "behavior_fingerprint": profile_behavior_fingerprint(profile),
        }
        for profile in sorted(profiles, key=lambda item: item.profile_id)
    ]
    candidate_set_fingerprint = _stable_hash(candidate_rows)
    config_fingerprint = _stable_hash(
        {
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
    )
    experiment_id = _stable_hash(
        {
            "protocol_version": GOVERNANCE_PROTOCOL["protocol_version"],
            "family_id": GOVERNANCE_PROTOCOL["family_id"],
            "protocol_fingerprint": protocol_fingerprint,
            "development_data_fingerprint": development_fingerprint,
            "candidate_set_fingerprint": candidate_set_fingerprint,
            "config_fingerprint": config_fingerprint,
        }
    )[:24]
    work = bars.copy()
    timestamps = pd.to_datetime(work["ts"], utc=True)
    return {
        "schema_version": GOVERNANCE_PROTOCOL["schema_version"],
        "experiment_id": experiment_id,
        "protocol_version": GOVERNANCE_PROTOCOL["protocol_version"],
        "family_id": GOVERNANCE_PROTOCOL["family_id"],
        "protocol_fingerprint": protocol_fingerprint,
        "development_data_fingerprint": development_fingerprint,
        "candidate_set_fingerprint": candidate_set_fingerprint,
        "config_fingerprint": config_fingerprint,
        "candidate_profiles": candidate_rows,
        "search_budget": budget,
        "multiplicity": {
            "method": GOVERNANCE_PROTOCOL["multiplicity_method"],
            "familywise_alpha": GOVERNANCE_PROTOCOL["familywise_alpha"],
            "incremental_test": GOVERNANCE_PROTOCOL["incremental_test"],
            "bootstrap_samples": GOVERNANCE_PROTOCOL["bootstrap_samples"],
            "bootstrap_block_size": GOVERNANCE_PROTOCOL["bootstrap_block_size"],
            "bootstrap_seed": GOVERNANCE_PROTOCOL["bootstrap_seed"],
        },
        "selection_splits": ["train", "validation"],
        "holdout_splits": ["test", "forward"],
        "full_data_start": timestamps.min().isoformat() if not timestamps.empty else "",
        "full_data_end": timestamps.max().isoformat() if not timestamps.empty else "",
        "full_bar_count": int(len(work)),
        "llm_used": False,
    }


def validate_search_budget(profiles: list[FactorProfile]) -> dict[str, Any]:
    profile_ids = [profile.profile_id for profile in profiles]
    if len(profile_ids) != len(set(profile_ids)):
        raise ValueError("factor profile IDs must be unique")
    registered = set(REGISTERED_PROFILE_IDS)
    supplied = set(profile_ids)
    if supplied != registered or len(profile_ids) != len(REGISTERED_PROFILE_IDS):
        missing = ", ".join(sorted(registered - supplied)) or "none"
        extra = ", ".join(sorted(supplied - registered)) or "none"
        raise ValueError(
            "stage-three candidate family must exactly match the registered profiles; "
            f"missing={missing}; extra={extra}"
        )
    if profile_ids.count("baseline") != 1:
        raise ValueError("search budget requires exactly one baseline profile")
    if len(profiles) > int(GOVERNANCE_PROTOCOL["max_candidates"]):
        raise ValueError("factor candidate count exceeds the registered search budget")

    non_control = [profile for profile in profiles if profile.profile_id != "baseline"]
    hypothesis_counts = Counter(profile_hypothesis_id(profile) for profile in non_control)
    if len(hypothesis_counts) > int(GOVERNANCE_PROTOCOL["max_non_control_hypotheses"]):
        raise ValueError("factor hypothesis count exceeds the registered search budget")
    oversized = sorted(
        hypothesis_id
        for hypothesis_id, count in hypothesis_counts.items()
        if count > int(GOVERNANCE_PROTOCOL["max_variants_per_hypothesis"])
    )
    if oversized:
        raise ValueError(f"hypothesis variant budget exceeded: {', '.join(oversized)}")

    fingerprints = [profile_behavior_fingerprint(profile) for profile in profiles]
    duplicates = sorted(
        fingerprint for fingerprint, count in Counter(fingerprints).items() if count > 1
    )
    if duplicates:
        raise ValueError(f"duplicate factor behavior fingerprints: {', '.join(duplicates)}")

    return {
        "candidate_limit": int(GOVERNANCE_PROTOCOL["max_candidates"]),
        "candidate_count": len(profiles),
        "non_control_hypothesis_limit": int(
            GOVERNANCE_PROTOCOL["max_non_control_hypotheses"]
        ),
        "non_control_hypothesis_count": len(hypothesis_counts),
        "variant_limit_per_hypothesis": int(
            GOVERNANCE_PROTOCOL["max_variants_per_hypothesis"]
        ),
        "variants_by_hypothesis": dict(sorted(hypothesis_counts.items())),
        "budget_exhausted": len(profiles) == int(GOVERNANCE_PROTOCOL["max_candidates"]),
    }


def profile_behavior_fingerprint(profile: FactorProfile) -> str:
    return _stable_hash(
        {
            "dimension": profile.dimension,
            "overrides": profile.params,
        }
    )[:16]


def profile_hypothesis_id(profile: FactorProfile) -> str:
    try:
        return str(HYPOTHESIS_ID_BY_PROFILE[profile.profile_id])
    except KeyError as exc:
        raise ValueError(
            f"profile {profile.profile_id} has no registered hypothesis ID"
        ) from exc


def equity_returns(equity_curve: pd.DataFrame) -> pd.Series:
    if equity_curve.empty or not {"ts", "equity"}.issubset(equity_curve.columns):
        return pd.Series(dtype=float)
    work = equity_curve[["ts", "equity"]].copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    work = work.sort_values("ts").drop_duplicates("ts", keep="last")
    equity = pd.Series(
        pd.to_numeric(work["equity"], errors="coerce").to_numpy(),
        index=work["ts"],
        dtype=float,
    )
    return equity.pct_change(fill_method=None).replace([np.inf, -np.inf], np.nan).fillna(0.0)


def paired_moving_block_bootstrap(
    candidate_returns: pd.Series,
    baseline_returns: pd.Series,
    samples: int,
    block_size: int,
    seed: int,
) -> BootstrapResult:
    aligned = pd.concat(
        [candidate_returns.rename("candidate"), baseline_returns.rename("baseline")],
        axis=1,
        join="inner",
    ).dropna()
    delta = (aligned["candidate"] - aligned["baseline"]).to_numpy(dtype=float)
    delta = delta[np.isfinite(delta)]
    if len(delta) < 2:
        return BootstrapResult(1.0, 0.0, int(len(delta)))

    observed = float(np.mean(delta))
    if observed <= 0:
        return BootstrapResult(1.0, observed, int(len(delta)))

    centered = delta - observed
    effective_block = max(1, min(int(block_size), len(centered)))
    blocks_per_sample = math.ceil(len(centered) / effective_block)
    offsets = np.arange(effective_block)
    rng = np.random.default_rng(int(seed))
    exceedances = 0
    for _ in range(int(samples)):
        starts = rng.integers(0, len(centered), size=blocks_per_sample)
        indexes = (starts[:, None] + offsets[None, :]) % len(centered)
        bootstrap_mean = float(np.mean(centered[indexes.ravel()[: len(centered)]]))
        exceedances += bootstrap_mean >= observed
    p_value = (exceedances + 1) / (int(samples) + 1)
    return BootstrapResult(float(p_value), observed, int(len(delta)))


def evaluate_multiplicity(
    profiles: list[FactorProfile],
    development_returns: dict[str, dict[str, pd.Series]],
) -> pd.DataFrame:
    baseline_by_split = development_returns.get("baseline", {})
    raw_results: dict[str, BootstrapResult] = {}
    profile_by_id = {profile.profile_id: profile for profile in profiles}
    for profile in profiles:
        if profile.profile_id == "baseline":
            continue
        candidate = _concatenate_split_returns(development_returns.get(profile.profile_id, {}))
        baseline = _concatenate_split_returns(baseline_by_split)
        seed = int(GOVERNANCE_PROTOCOL["bootstrap_seed"]) + int(
            profile_behavior_fingerprint(profile)[:8], 16
        )
        raw_results[profile.profile_id] = paired_moving_block_bootstrap(
            candidate,
            baseline,
            samples=int(GOVERNANCE_PROTOCOL["bootstrap_samples"]),
            block_size=int(GOVERNANCE_PROTOCOL["bootstrap_block_size"]),
            seed=seed,
        )

    adjusted = holm_adjusted_p_values(
        {profile_id: result.raw_p_value for profile_id, result in raw_results.items()}
    )
    alpha = float(GOVERNANCE_PROTOCOL["familywise_alpha"])
    rows = []
    for profile_id in sorted(raw_results):
        result = raw_results[profile_id]
        profile = profile_by_id[profile_id]
        rows.append(
            {
                "profile_id": profile_id,
                "hypothesis_id": profile_hypothesis_id(profile),
                "behavior_fingerprint": profile_behavior_fingerprint(profile),
                "raw_p_value": result.raw_p_value,
                "holm_adjusted_p_value": adjusted[profile_id],
                "familywise_alpha": alpha,
                "reject_incremental_null": adjusted[profile_id] <= alpha,
                "observed_mean_daily_increment": result.observed_mean_daily_increment,
                "observation_count": result.observation_count,
            }
        )
    return pd.DataFrame(rows)


def holm_adjusted_p_values(p_values: dict[str, float]) -> dict[str, float]:
    if not p_values:
        return {}
    ordered = sorted(p_values.items(), key=lambda item: (float(item[1]), item[0]))
    count = len(ordered)
    adjusted: dict[str, float] = {}
    running_max = 0.0
    for index, (name, p_value) in enumerate(ordered):
        scaled = min(1.0, (count - index) * float(p_value))
        running_max = max(running_max, scaled)
        adjusted[name] = running_max
    return adjusted


def register_experiment(ledger_path: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        cohort = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("family_id") == manifest["family_id"]
            and event.get("development_data_fingerprint")
            == manifest["development_data_fingerprint"]
        ]
        conflicts = [
            event
            for event in cohort
            if event.get("experiment_id") != manifest["experiment_id"]
        ]
        if conflicts:
            raise ValueError(
                "research family is already locked for this development dataset; "
                "candidate or protocol drift is not allowed"
            )
        mismatched = [
            event
            for event in cohort
            if event.get("experiment_id") == manifest["experiment_id"]
            and (
                event.get("candidate_set_fingerprint")
                != manifest["candidate_set_fingerprint"]
                or event.get("config_fingerprint") != manifest["config_fingerprint"]
                or event.get("protocol_version") != manifest["protocol_version"]
                or event.get("protocol_fingerprint")
                != manifest["protocol_fingerprint"]
            )
        ]
        if mismatched:
            raise ValueError("experiment ID does not match the registered manifest")
        prior = [
            event for event in cohort if event.get("experiment_id") == manifest["experiment_id"]
        ]
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "registered",
            "event_sequence": len(events) + 1,
            "registered_at": _utc_now(),
            "experiment_id": manifest["experiment_id"],
            "family_id": manifest["family_id"],
            "protocol_version": manifest["protocol_version"],
            "protocol_fingerprint": manifest["protocol_fingerprint"],
            "development_data_fingerprint": manifest["development_data_fingerprint"],
            "candidate_set_fingerprint": manifest["candidate_set_fingerprint"],
            "config_fingerprint": manifest["config_fingerprint"],
            "attempt": len(prior) + 1,
            "registration_type": "replication" if prior else "new",
            "budget_consumed": not prior,
            "candidate_profiles": [
                row["profile_id"] for row in manifest["candidate_profiles"]
            ],
            "hypothesis_ids": sorted(
                {
                    row["hypothesis_id"]
                    for row in manifest["candidate_profiles"]
                    if row["profile_id"] != "baseline"
                }
            ),
        }

    return _append_ledger_event(Path(ledger_path), build_event)


def complete_experiment(
    ledger_path: Path,
    manifest: dict[str, Any],
    best_factor_profile: dict[str, Any],
) -> dict[str, Any]:
    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        registrations = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("experiment_id") == manifest["experiment_id"]
        ]
        if not registrations:
            raise ValueError("experiment must be registered before completion")
        multiplicity = best_factor_profile.get("multiplicity", {})
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "completed",
            "event_sequence": len(events) + 1,
            "completed_at": _utc_now(),
            "experiment_id": manifest["experiment_id"],
            "family_id": manifest["family_id"],
            "attempt": len(registrations),
            "rank_winner": best_factor_profile.get("rank_winner", ""),
            "selected_profile": best_factor_profile.get("selected_profile", ""),
            "promoted": bool(best_factor_profile.get("promoted", False)),
            "winner_holm_adjusted_p_value": multiplicity.get(
                "holm_adjusted_p_value", 1.0
            ),
            "winner_reject_incremental_null": bool(
                multiplicity.get("reject_incremental_null", False)
            ),
            "holdout_accessed": True,
            "holdout_metrics_redacted": True,
            "llm_used": False,
        }

    return _append_ledger_event(Path(ledger_path), build_event)


def fail_experiment(
    ledger_path: Path,
    manifest: dict[str, Any],
    error_type: str,
) -> dict[str, Any]:
    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        registrations = [
            event
            for event in events
            if event.get("event_type") == "registered"
            and event.get("experiment_id") == manifest["experiment_id"]
        ]
        if not registrations:
            raise ValueError("experiment must be registered before failure is recorded")
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "failed",
            "event_sequence": len(events) + 1,
            "failed_at": _utc_now(),
            "experiment_id": manifest["experiment_id"],
            "family_id": manifest["family_id"],
            "attempt": len(registrations),
            "error_type": str(error_type),
            "holdout_accessed": None,
            "llm_used": False,
        }

    return _append_ledger_event(Path(ledger_path), build_event)


def read_experiment_ledger(ledger_path: Path) -> list[dict[str, Any]]:
    path = Path(ledger_path)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        return _parse_ledger(handle.read())


def _development_data_fingerprint(bars: pd.DataFrame) -> str:
    splits = split_bars(bars)
    frames = []
    for split_name in ("train", "validation"):
        frame = splits[split_name].copy()
        frame.insert(0, "development_split", split_name)
        frames.append(frame)
    work = pd.concat(frames, ignore_index=True)
    columns = [
        column
        for column in (
            "development_split",
            "symbol",
            "ts",
            "open",
            "high",
            "low",
            "close",
            "volume",
        )
        if column in work
    ]
    work = work[columns].copy()
    for column in ("development_split", "symbol"):
        if column in work:
            work[column] = work[column].astype("string").fillna("")
    if "ts" in work:
        work["ts"] = pd.to_datetime(
            work["ts"], utc=True, errors="raise"
        ).astype("int64")
    for column in ("open", "high", "low", "close", "volume"):
        if column in work:
            work[column] = pd.to_numeric(
                work[column], errors="raise"
            ).astype("float64")
    work = work.sort_values(
        columns,
        kind="mergesort",
        na_position="last",
    ).reset_index(drop=True)
    hashed = pd.util.hash_pandas_object(work, index=False).to_numpy(dtype="uint64")
    digest = hashlib.sha256()
    digest.update(
        json.dumps(columns, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    )
    digest.update(hashed.tobytes())
    return digest.hexdigest()


def _concatenate_split_returns(split_returns: dict[str, pd.Series]) -> pd.Series:
    parts = []
    for split_name in ("train", "validation"):
        series = split_returns.get(split_name, pd.Series(dtype=float))
        if not series.empty:
            parts.append(series)
    if not parts:
        return pd.Series(dtype=float)
    return pd.concat(parts).sort_index()


def _append_ledger_event(
    ledger_path: Path,
    build_event: Callable[[list[dict[str, Any]]], dict[str, Any]],
) -> dict[str, Any]:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            events = _parse_ledger(handle.read())
            event = build_event(events)
            handle.seek(0, os.SEEK_END)
            handle.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
            return event
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def _parse_ledger(raw: str) -> list[dict[str, Any]]:
    events = []
    for line_number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"invalid experiment ledger JSON on line {line_number}") from exc
        if not isinstance(event, dict):
            raise ValueError(f"invalid experiment ledger event on line {line_number}")
        events.append(event)
    return events


def _stable_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
