from __future__ import annotations

import fcntl
import hashlib
import json
import os
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable

from chanback.backtrader_bollinger.approved_factors import (
    APPROVED_CARD_IDS,
    COMMON_WARMUP_BARS,
    REGISTERED_CANDIDATE_IDS,
    implementation_spec_rows,
)
from chanback.backtrader_bollinger.factors import FROZEN_STAGE_ONE_PARAMS
from chanback.backtrader_bollinger.hypothesis_discovery import (
    load_json_object,
    validate_hypothesis_batch,
)


_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_SOURCE_BATCH_PATH = (
    _PROJECT_ROOT / "docs" / "research" / "tsla_stage4_llm_batch.json"
)
_SOURCE_HYPOTHESIS_LEDGER = (
    _PROJECT_ROOT
    / "docs"
    / "research"
    / "tsla_stage4_hypothesis_ledger_snapshot.jsonl"
)
_PREREGISTRATION_LEDGER = (
    _PROJECT_ROOT
    / "outputs"
    / "research_ledger"
    / "backtrader_approved_factor_preregistrations.jsonl"
)

PREREGISTRATION_PROTOCOL = MappingProxyType(
    {
        "schema_version": 1,
        "protocol_version": "stage5-v1",
        "family_id": "tsla_approved_factor_implementations_v1",
        "candidate_count": 4,
        "non_control_hypothesis_count": 3,
        "maximum_variants_per_hypothesis": 1,
        "candidate_composition": "control_plus_single_factor_candidates",
        "interaction_candidates_allowed": False,
        "factor_state_timing": "strictly_lagged_one_bar",
        "factor_state_construction": "full_chronology_before_split",
        "common_warmup_bars": COMMON_WARMUP_BARS,
        "common_eligibility_rule": "all_approved_factors_ready",
        "selection_splits": ["train", "validation"],
        "holdout_splits": ["test", "forward"],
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

_CANDIDATE_TEMPLATES = (
    {
        "candidate_id": "baseline",
        "hypothesis_id": "control",
        "card_id": None,
        "primitive_id": None,
        "implementation_id": "stage3_baseline_control",
        "policy_code": "frozen_stage3_baseline",
        "factor_count": 0,
        "interaction_terms": [],
    },
    {
        "candidate_id": "volatility_state_sizing",
        "hypothesis_id": "hyp_volatility_state",
        "card_id": "hyp_volatility_state",
        "primitive_id": "realized_volatility_regime",
        "implementation_id": "volatility_state_sizing",
        "policy_code": "clip_ratio_and_never_lever",
        "factor_count": 1,
        "interaction_terms": [],
    },
    {
        "candidate_id": "momentum_persistence_confirmation",
        "hypothesis_id": "hyp_momentum_persistence",
        "card_id": "hyp_momentum_persistence",
        "primitive_id": "momentum_persistence",
        "implementation_id": "momentum_persistence_confirmation",
        "policy_code": "confirm_only_when_both_horizons_match_side",
        "factor_count": 1,
        "interaction_terms": [],
    },
    {
        "candidate_id": "drawdown_state_gate",
        "hypothesis_id": "hyp_drawdown_state",
        "card_id": "hyp_drawdown_state",
        "primitive_id": "drawdown_state",
        "implementation_id": "drawdown_state_gate",
        "policy_code": "block_long_below_registered_drawdown_gate",
        "factor_count": 1,
        "interaction_terms": [],
    },
)

_SOURCE_EVENT_KEYS = {
    "schema_version",
    "event_type",
    "event_sequence",
    "registered_at",
    "batch_id",
    "family_id",
    "protocol_version",
    "protocol_fingerprint",
    "context_fingerprint",
    "source_experiment_id",
    "proposal_fingerprint",
    "reflection_fingerprint",
    "attempt",
    "registration_type",
    "discovery_budget_consumed",
    "final_card_ids",
    "final_primitive_ids",
    "rejected_card_ids",
    "proposal_model",
    "reflection_model",
    "approval_status",
    "llm_used",
    "backtest_authorized",
    "statistical_budget_consumed",
    "holdout_accessed",
}
_PREREGISTRATION_EVENT_KEYS = {
    "schema_version",
    "event_type",
    "event_sequence",
    "registered_at",
    "preregistration_id",
    "family_id",
    "protocol_version",
    "protocol_fingerprint",
    "source_batch_id",
    "source_registration_fingerprint",
    "implementation_source_sha256",
    "implementation_spec_fingerprint",
    "candidate_set_fingerprint",
    "attempt",
    "registration_type",
    "preregistration_budget_consumed",
    "candidate_ids",
    "hypothesis_ids",
    "human_approval_recorded",
    "implementation_authorized",
    "backtest_authorized",
    "development_backtest_authorized",
    "holdout_access_authorized",
    "market_data_accessed",
    "statistical_budget_reserved",
    "statistical_budget_consumed",
    "llm_used_for_implementation",
}


def protocol_snapshot() -> dict[str, Any]:
    return deepcopy(dict(PREREGISTRATION_PROTOCOL))


def candidate_template_rows() -> list[dict[str, Any]]:
    return deepcopy(list(_CANDIDATE_TEMPLATES))


def build_preregistration_manifest() -> dict[str, Any]:
    manifest = _build_canonical_manifest_without_validation()
    validate_preregistration_manifest(manifest)
    return manifest


def validate_preregistration_manifest(manifest: dict[str, Any]) -> None:
    expected_keys = {
        "schema_version",
        "preregistration_id",
        "family_id",
        "protocol_version",
        "protocol_fingerprint",
        "source_batch_id",
        "source_context_fingerprint",
        "source_registration_fingerprint",
        "source_stage3_experiment_id",
        "source_stage3_config_fingerprint",
        "approved_card_ids",
        "approval_record",
        "implementation_source_sha256",
        "implementation_spec_fingerprint",
        "implementation_specs",
        "frozen_stage_one_params",
        "candidate_set_fingerprint",
        "candidate_family",
        "statistical_protocol",
        "execution_boundary",
        "human_approval_recorded",
        "implementation_authorized",
        "backtest_authorized",
        "development_backtest_authorized",
        "holdout_access_authorized",
        "market_data_accessed",
        "statistical_budget_reserved",
        "statistical_budget_consumed",
        "llm_used_for_implementation",
        "manifest_fingerprint",
    }
    _require_exact_keys(manifest, expected_keys, "stage-five manifest")
    if (
        manifest["human_approval_recorded"] is not True
        or manifest["implementation_authorized"] is not True
        or manifest["backtest_authorized"] is not False
        or manifest["development_backtest_authorized"] is not False
        or manifest["holdout_access_authorized"] is not False
        or manifest["market_data_accessed"] is not False
        or manifest["statistical_budget_reserved"] is not True
        or manifest["statistical_budget_consumed"] is not False
        or manifest["llm_used_for_implementation"] is not False
    ):
        raise ValueError("stage-five manifest permissions are invalid")
    fingerprint_payload = deepcopy(manifest)
    fingerprint = fingerprint_payload.pop("manifest_fingerprint")
    if fingerprint != _stable_hash(fingerprint_payload):
        raise ValueError("stage-five manifest fingerprint is invalid")
    expected = _build_canonical_manifest_without_validation()
    if manifest != expected:
        raise ValueError(
            "stage-five manifest has drifted from the canonical approved family"
        )


def register_preregistration(manifest: dict[str, Any]) -> dict[str, Any]:
    validate_preregistration_manifest(manifest)

    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        for event in events:
            _validate_preregistration_event(event)
        cohort = [
            event
            for event in events
            if event["family_id"] == manifest["family_id"]
            and event["source_batch_id"] == manifest["source_batch_id"]
        ]
        conflicts = [
            event
            for event in cohort
            if event["preregistration_id"] != manifest["preregistration_id"]
        ]
        if conflicts:
            raise ValueError(
                "approved factor family is already locked for this source batch"
            )
        return {
            "schema_version": manifest["schema_version"],
            "event_type": "approved_factor_family_preregistered",
            "event_sequence": len(events) + 1,
            "registered_at": _utc_now(),
            "preregistration_id": manifest["preregistration_id"],
            "family_id": manifest["family_id"],
            "protocol_version": manifest["protocol_version"],
            "protocol_fingerprint": manifest["protocol_fingerprint"],
            "source_batch_id": manifest["source_batch_id"],
            "source_registration_fingerprint": manifest[
                "source_registration_fingerprint"
            ],
            "implementation_source_sha256": manifest[
                "implementation_source_sha256"
            ],
            "implementation_spec_fingerprint": manifest[
                "implementation_spec_fingerprint"
            ],
            "candidate_set_fingerprint": manifest[
                "candidate_set_fingerprint"
            ],
            "attempt": len(cohort) + 1,
            "registration_type": "replication" if cohort else "new",
            "preregistration_budget_consumed": not cohort,
            "candidate_ids": [
                row["candidate_id"] for row in manifest["candidate_family"]
            ],
            "hypothesis_ids": [
                row["hypothesis_id"]
                for row in manifest["candidate_family"]
                if row["candidate_id"] != "baseline"
            ],
            "human_approval_recorded": True,
            "implementation_authorized": True,
            "backtest_authorized": False,
            "development_backtest_authorized": False,
            "holdout_access_authorized": False,
            "market_data_accessed": False,
            "statistical_budget_reserved": True,
            "statistical_budget_consumed": False,
            "llm_used_for_implementation": False,
        }

    return _append_ledger_event(_PREREGISTRATION_LEDGER, build_event)


def read_preregistration_ledger() -> list[dict[str, Any]]:
    events = _read_jsonl(_PREREGISTRATION_LEDGER)
    for event in events:
        _validate_preregistration_event(event)
    return events


def write_preregistration_outputs(
    output_dir: Path,
    manifest: dict[str, Any],
    ledger_event: dict[str, Any],
) -> None:
    validate_preregistration_manifest(manifest)
    _validate_preregistration_event(ledger_event)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "factor_preregistration.json", manifest)
    _write_json(
        output_dir / "implementation_specs.json",
        manifest["implementation_specs"],
    )
    _write_json(
        output_dir / "candidate_family.json",
        manifest["candidate_family"],
    )
    _write_json(
        output_dir / "statistical_protocol.json",
        manifest["statistical_protocol"],
    )
    _write_json(
        output_dir / "preregistration_ledger_event.json",
        ledger_event,
    )
    (output_dir / "report.md").write_text(
        build_preregistration_report(manifest, ledger_event),
        encoding="utf-8",
    )


def build_preregistration_report(
    manifest: dict[str, Any],
    ledger_event: dict[str, Any],
) -> str:
    validate_preregistration_manifest(manifest)
    _validate_preregistration_event(ledger_event)
    lines = [
        "# TSLA 已批准因子实现预注册：阶段五",
        "",
        "## 边界",
        "",
        "- 本阶段记录人工批准并冻结确定性实现，不运行 Backtrader。",
        "- 因子状态严格使用前一根及更早数据。",
        "- 四个候选统一等待全部因子就绪，避免不同 warmup 造成偏差。",
        "- 当前只预留统计预算；开发期回测和留出集访问均未授权。",
        "",
        "## 预注册",
        "",
        f"- Preregistration ID: `{manifest['preregistration_id']}`",
        f"- Source batch: `{manifest['source_batch_id']}`",
        f"- Registration: `{ledger_event['registration_type']}`",
        f"- Implementation source SHA256: "
        f"`{manifest['implementation_source_sha256']}`",
        f"- Candidate set fingerprint: "
        f"`{manifest['candidate_set_fingerprint']}`",
        "",
        "## 固定候选家族",
        "",
    ]
    for candidate in manifest["candidate_family"]:
        lines.append(
            f"- `{candidate['candidate_id']}`: "
            f"`{candidate['policy_code']}`"
        )
    protocol = manifest["statistical_protocol"]
    lines.extend(
        [
            "",
            "## 统计协议",
            "",
            f"- Candidates: `{protocol['candidate_count']}`",
            f"- Non-control hypotheses: "
            f"`{protocol['non_control_hypothesis_count']}`",
            f"- Multiplicity: `{protocol['multiplicity_method']}`",
            f"- Familywise alpha: `{protocol['familywise_alpha']}`",
            f"- Common warmup bars: `{protocol['common_warmup_bars']}`",
            "- Selection splits: `train, validation`",
            "- Holdout splits: `test, forward` (locked)",
            "",
            "## 下一门槛",
            "",
            "下一阶段需要再次获得指令，才能把这些实现接入独立的",
            "开发期 runner。当前预注册不授权任何回测或绩效结论。",
        ]
    )
    return "\n".join(lines) + "\n"


def _build_canonical_manifest_without_validation() -> dict[str, Any]:
    source_batch, source_registration = _validated_source()
    source_sha = _implementation_source_sha256()
    specs = implementation_spec_rows()
    spec_fingerprint = _stable_hash(specs)
    candidate_rows = _build_candidate_rows(
        specs,
        source_sha,
        source_batch["context_snapshot"]["source_research"][
            "config_fingerprint"
        ],
    )
    protocol = protocol_snapshot()
    protocol_fingerprint = _stable_hash(protocol)
    source_registration_fingerprint = _stable_hash(source_registration)
    candidate_set_fingerprint = _stable_hash(candidate_rows)
    identity = {
        "family_id": protocol["family_id"],
        "protocol_fingerprint": protocol_fingerprint,
        "source_batch_id": source_batch["batch_id"],
        "source_registration_fingerprint": source_registration_fingerprint,
        "implementation_source_sha256": source_sha,
        "implementation_spec_fingerprint": spec_fingerprint,
        "candidate_set_fingerprint": candidate_set_fingerprint,
    }
    manifest = {
        "schema_version": protocol["schema_version"],
        "preregistration_id": _stable_hash(identity)[:24],
        "family_id": protocol["family_id"],
        "protocol_version": protocol["protocol_version"],
        "protocol_fingerprint": protocol_fingerprint,
        "source_batch_id": source_batch["batch_id"],
        "source_context_fingerprint": source_batch["context_fingerprint"],
        "source_registration_fingerprint": source_registration_fingerprint,
        "source_stage3_experiment_id": source_batch["source_experiment_id"],
        "source_stage3_config_fingerprint": source_batch[
            "context_snapshot"
        ]["source_research"]["config_fingerprint"],
        "approved_card_ids": list(APPROVED_CARD_IDS),
        "approval_record": {
            "status": "approved_for_deterministic_implementation",
            "scope": "all_stage4_final_cards",
            "basis": "user_enter_next_stage_instruction",
        },
        "implementation_source_sha256": source_sha,
        "implementation_spec_fingerprint": spec_fingerprint,
        "implementation_specs": specs,
        "frozen_stage_one_params": dict(FROZEN_STAGE_ONE_PARAMS),
        "candidate_set_fingerprint": candidate_set_fingerprint,
        "candidate_family": candidate_rows,
        "statistical_protocol": protocol,
        "execution_boundary": {
            "factor_state_input": "no_market_data_loaded_in_stage5",
            "factor_state_timing": "strictly_lagged_one_bar",
            "factor_state_construction": "full_chronology_before_split",
            "common_eligibility_rule": "all_approved_factors_ready",
            "common_warmup_bars": COMMON_WARMUP_BARS,
            "selection_splits": ["train", "validation"],
            "holdout_splits": ["test", "forward"],
        },
        "human_approval_recorded": True,
        "implementation_authorized": True,
        "backtest_authorized": False,
        "development_backtest_authorized": False,
        "holdout_access_authorized": False,
        "market_data_accessed": False,
        "statistical_budget_reserved": True,
        "statistical_budget_consumed": False,
        "llm_used_for_implementation": False,
    }
    fingerprint_payload = deepcopy(manifest)
    manifest["manifest_fingerprint"] = _stable_hash(fingerprint_payload)
    return manifest


def _validated_source() -> tuple[dict[str, Any], dict[str, Any]]:
    source_batch = load_json_object(_SOURCE_BATCH_PATH)
    validate_hypothesis_batch(source_batch)
    if (
        source_batch["batch_id"] != "5704a63b9986105e9c302274"
        or source_batch["approval_status"] != "pending_human_review"
        or source_batch["backtest_authorized"] is not False
        or source_batch["statistical_budget_consumed"] is not False
        or source_batch["holdout_accessed"] is not False
    ):
        raise ValueError("stage-five source batch permissions are invalid")
    final_cards = source_batch["final_cards"]
    if [card["card_id"] for card in final_cards] != list(APPROVED_CARD_IDS):
        raise ValueError("stage-five source cards do not match human approval")

    events = _read_jsonl(_SOURCE_HYPOTHESIS_LEDGER)
    if not events:
        raise ValueError("stage-four hypothesis ledger is empty")
    for event in events:
        _require_exact_keys(event, _SOURCE_EVENT_KEYS, "stage-four event")
        registration_type = event["registration_type"]
        if registration_type not in {"new", "replication"}:
            raise ValueError("stage-four registration type is invalid")
        expected_budget = registration_type == "new"
        if event["discovery_budget_consumed"] is not expected_budget:
            raise ValueError("stage-four discovery budget flag is invalid")
        if (
            event["event_type"] != "hypothesis_batch_registered"
            or event["batch_id"] != source_batch["batch_id"]
            or event["family_id"] != source_batch["family_id"]
            or event["protocol_fingerprint"]
            != source_batch["protocol_fingerprint"]
            or event["context_fingerprint"]
            != source_batch["context_fingerprint"]
            or event["proposal_fingerprint"]
            != source_batch["proposal_fingerprint"]
            or event["reflection_fingerprint"]
            != source_batch["reflection_fingerprint"]
            or event["final_card_ids"] != list(APPROVED_CARD_IDS)
            or event["approval_status"] != "pending_human_review"
            or event["llm_used"] is not True
            or event["backtest_authorized"] is not False
            or event["statistical_budget_consumed"] is not False
            or event["holdout_accessed"] is not False
        ):
            raise ValueError("stage-four hypothesis ledger does not match source")
    new_events = [
        event for event in events if event["registration_type"] == "new"
    ]
    if len(new_events) != 1 or new_events[0][
        "discovery_budget_consumed"
    ] is not True:
        raise ValueError("stage-four source requires one new registration")
    lock_keys = {
        "batch_id",
        "family_id",
        "protocol_version",
        "protocol_fingerprint",
        "context_fingerprint",
        "source_experiment_id",
        "proposal_fingerprint",
        "reflection_fingerprint",
        "final_card_ids",
        "final_primitive_ids",
        "rejected_card_ids",
        "approval_status",
        "llm_used",
        "backtest_authorized",
        "statistical_budget_consumed",
        "holdout_accessed",
    }
    source_registration = {
        key: new_events[0][key] for key in sorted(lock_keys)
    }
    return source_batch, source_registration


def _build_candidate_rows(
    specs: list[dict[str, Any]],
    source_sha: str,
    stage3_config_fingerprint: str,
) -> list[dict[str, Any]]:
    specs_by_id = {row["implementation_id"]: row for row in specs}
    rows = []
    for template in _CANDIDATE_TEMPLATES:
        if template["candidate_id"] == "baseline":
            implementation_payload = {
                "implementation_id": template["implementation_id"],
                "frozen_stage_one_params": dict(FROZEN_STAGE_ONE_PARAMS),
                "stage3_config_fingerprint": stage3_config_fingerprint,
            }
        else:
            implementation_payload = {
                "source_sha256": source_sha,
                "spec": specs_by_id[template["implementation_id"]],
            }
        implementation_fingerprint = _stable_hash(
            implementation_payload
        )[:16]
        behavior_payload = {
            **template,
            "implementation_fingerprint": implementation_fingerprint,
            "common_eligibility_rule": "all_approved_factors_ready",
        }
        rows.append(
            {
                **behavior_payload,
                "behavior_fingerprint": _stable_hash(behavior_payload)[:16],
            }
        )
    if tuple(row["candidate_id"] for row in rows) != REGISTERED_CANDIDATE_IDS:
        raise ValueError("stage-five candidate templates have drifted")
    return rows


def _implementation_source_sha256() -> str:
    source_path = Path(__file__).with_name("approved_factors.py")
    return hashlib.sha256(source_path.read_bytes()).hexdigest()


def _validate_preregistration_event(event: dict[str, Any]) -> None:
    _require_exact_keys(
        event,
        _PREREGISTRATION_EVENT_KEYS,
        "stage-five ledger event",
    )
    protocol = PREREGISTRATION_PROTOCOL
    registration_type = event["registration_type"]
    if registration_type not in {"new", "replication"}:
        raise ValueError("stage-five registration type is invalid")
    expected_budget = registration_type == "new"
    fingerprints = (
        event["protocol_fingerprint"],
        event["source_registration_fingerprint"],
        event["implementation_source_sha256"],
        event["implementation_spec_fingerprint"],
        event["candidate_set_fingerprint"],
    )
    if (
        event["schema_version"] != protocol["schema_version"]
        or event["event_type"] != "approved_factor_family_preregistered"
        or event["family_id"] != protocol["family_id"]
        or event["protocol_version"] != protocol["protocol_version"]
        or event["source_batch_id"] != "5704a63b9986105e9c302274"
        or len(str(event["preregistration_id"])) != 24
        or any(not _is_sha256(value) for value in fingerprints)
        or event["candidate_ids"] != list(REGISTERED_CANDIDATE_IDS)
        or event["hypothesis_ids"] != list(APPROVED_CARD_IDS)
        or event["preregistration_budget_consumed"] is not expected_budget
        or event["human_approval_recorded"] is not True
        or event["implementation_authorized"] is not True
        or event["backtest_authorized"] is not False
        or event["development_backtest_authorized"] is not False
        or event["holdout_access_authorized"] is not False
        or event["market_data_accessed"] is not False
        or event["statistical_budget_reserved"] is not True
        or event["statistical_budget_consumed"] is not False
        or event["llm_used_for_implementation"] is not False
    ):
        raise ValueError("stage-five ledger event is invalid")


def _is_sha256(value: Any) -> bool:
    text = str(value)
    if len(text) != 64:
        return False
    try:
        int(text, 16)
    except ValueError:
        return False
    return text == text.lower()


def _append_ledger_event(
    ledger_path: Path,
    build_event: Callable[[list[dict[str, Any]]], dict[str, Any]],
) -> dict[str, Any]:
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    with ledger_path.open("a+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.seek(0)
            events = _parse_jsonl(handle.read())
            event = build_event(events)
            handle.seek(0, os.SEEK_END)
            handle.write(
                json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n"
            )
            handle.flush()
            os.fsync(handle.fileno())
            return event
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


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
                f"invalid research ledger JSON on line {line_number}"
            ) from exc
        if not isinstance(event, dict):
            raise ValueError(
                f"invalid research ledger event on line {line_number}"
            )
        events.append(event)
    return events


def _require_exact_keys(
    value: dict[str, Any],
    required: set[str],
    label: str,
) -> None:
    if not isinstance(value, dict):
        raise ValueError(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - required
    if missing or extra:
        raise ValueError(
            f"{label} has invalid keys: missing={sorted(missing)}, "
            f"extra={sorted(extra)}"
        )


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _stable_hash(value: Any) -> str:
    raw = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
