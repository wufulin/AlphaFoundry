from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable

from chanback.backtrader_bollinger.governance import read_experiment_ledger

_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_STAGE3_RESEARCH_LEDGER = (
    _PROJECT_ROOT
    / "outputs"
    / "research_ledger"
    / "backtrader_bollinger_factors.jsonl"
)
_HYPOTHESIS_DISCOVERY_LEDGER = (
    _PROJECT_ROOT
    / "outputs"
    / "research_ledger"
    / "backtrader_factor_hypotheses.jsonl"
)

DISCOVERY_PROTOCOL = MappingProxyType(
    {
        "schema_version": 1,
        "protocol_version": "stage4-v2",
        "family_id": "tsla_factor_hypothesis_discovery_v1",
        "proposal_card_count": 5,
        "minimum_final_cards": 2,
        "maximum_final_cards": 4,
        "maximum_batches_per_context": 1,
        "backtest_authorized": False,
        "statistical_budget_consumed": False,
        "human_approval_required": True,
        "implementation_language": "registered_codes_only",
    }
)

PRIMITIVE_LIBRARY = (
    {
        "primitive_id": "realized_volatility_regime",
        "title": "Lagged volatility exposure state",
        "description": "Lagged close-to-close volatility state.",
        "data_columns": ["close"],
        "allowed_roles": ["regime_filter", "position_sizing"],
        "allowed_horizons": ["medium", "long", "multi_horizon"],
        "thesis_code": "volatility_state_changes_breakout_quality",
        "thesis": (
            "Breakout quality changes across persistent lagged volatility states."
        ),
        "mechanism_code": "scale_exposure_by_lagged_volatility_state",
        "mechanism": (
            "Lagged volatility state separates clustered risk from calmer signal "
            "environments."
        ),
        "falsification_code": "reject_without_robustness_gain",
        "falsification": (
            "Reject when development robustness does not improve relative to control."
        ),
    },
    {
        "primitive_id": "true_range_expansion",
        "title": "Lagged range expansion confirmation",
        "description": "Lagged true-range expansion relative to its own history.",
        "data_columns": ["high", "low", "close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["short", "medium"],
        "thesis_code": "range_expansion_changes_breakout_persistence",
        "thesis": (
            "Breakout persistence changes when lagged traded range is expanding."
        ),
        "mechanism_code": "separate_price_discovery_from_close_noise",
        "mechanism": (
            "Range expansion separates broad price discovery from isolated close noise."
        ),
        "falsification_code": "reject_without_false_breakout_reduction",
        "falsification": (
            "Reject when development evidence does not reduce false breakouts."
        ),
    },
    {
        "primitive_id": "momentum_persistence",
        "title": "Persistent directional momentum state",
        "description": "Agreement of lagged returns across registered horizons.",
        "data_columns": ["close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["medium", "long", "multi_horizon"],
        "thesis_code": "persistent_momentum_changes_directional_information",
        "thesis": (
            "Breakouts aligned with persistent lagged momentum carry more "
            "directional information."
        ),
        "mechanism_code": "separate_repricing_from_short_displacement",
        "mechanism": (
            "Agreement across lagged horizons separates repricing from short "
            "displacement."
        ),
        "falsification_code": "reject_without_directional_robustness_gain",
        "falsification": (
            "Reject when development robustness does not improve for aligned signals."
        ),
    },
    {
        "primitive_id": "trend_strength_state",
        "title": "Directional trend strength state",
        "description": "Lagged directional trend-strength state from OHLC data.",
        "data_columns": ["high", "low", "close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["medium", "long"],
        "thesis_code": "trend_strength_changes_breakout_continuation",
        "thesis": (
            "Breakout continuation changes with coherent lagged directional movement."
        ),
        "mechanism_code": "filter_weak_directional_movement",
        "mechanism": (
            "Trend strength separates coherent movement from weak directional noise."
        ),
        "falsification_code": "reject_without_stability_gain",
        "falsification": (
            "Reject when development outcomes do not become more stable."
        ),
    },
    {
        "primitive_id": "overnight_gap_state",
        "title": "Lagged overnight gap state",
        "description": "Lagged overnight gap direction and magnitude state.",
        "data_columns": ["open", "close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["short", "medium"],
        "thesis_code": "gap_state_changes_breakout_follow_through",
        "thesis": (
            "Breakout follow through changes across persistent lagged gap states."
        ),
        "mechanism_code": "separate_overnight_repricing_from_session_flow",
        "mechanism": (
            "Gap state separates overnight repricing from regular session flow."
        ),
        "falsification_code": "reject_without_follow_through_gain",
        "falsification": (
            "Reject when development follow through does not improve."
        ),
    },
    {
        "primitive_id": "drawdown_state",
        "title": "Lagged drawdown regime filter",
        "description": "Lagged drawdown state relative to a rolling price peak.",
        "data_columns": ["close"],
        "allowed_roles": ["regime_filter", "position_sizing"],
        "allowed_horizons": ["medium", "long"],
        "thesis_code": "drawdown_state_changes_long_breakout_behavior",
        "thesis": (
            "Long breakout behavior changes across lagged drawdown states."
        ),
        "mechanism_code": "separate_recovery_from_trend_continuation",
        "mechanism": (
            "Drawdown state separates recovery regimes from trend continuation."
        ),
        "falsification_code": "reject_without_regime_difference",
        "falsification": (
            "Reject when development evidence shows no robust regime difference."
        ),
    },
)

_PRIMITIVE_BY_ID = {row["primitive_id"]: row for row in PRIMITIVE_LIBRARY}
_RAW_CARD_KEYS = {
    "card_id",
    "primitive_id",
    "role",
    "direction_scope",
    "horizon_bucket",
    "thesis_code",
    "mechanism_code",
    "falsification_code",
}
_DIRECTION_SCOPES = {"long", "short", "both"}
_REFLECTION_DECISIONS = {"retain", "revise", "reject"}
_REFLECTION_ISSUES = {
    "none",
    "duplicate",
    "unfalsifiable",
    "data_unavailable",
    "lookahead_risk",
    "implicit_parameter_tuning",
    "weak_mechanism",
    "scope_overlap",
}
_PORTFOLIO_ASSESSMENTS = {
    "primitive_diversity",
    "role_diversity",
    "directional_diversity",
    "lagged_data_only",
    "exhausted_family_avoided",
    "implementation_overlap_reduced",
}
_CARD_ID = re.compile(r"^hyp_[a-z][a-z_]{2,48}$")
_IDENTIFIER = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_FORBIDDEN_SOURCE_KEYS = {
    "test",
    "forward",
    "test_return",
    "test_sharpe",
    "test_alpha",
    "forward_return",
    "forward_sharpe",
    "forward_alpha",
    "total_return",
    "annual_return",
    "annualized_alpha",
    "sharpe",
    "max_drawdown",
    "volatility_matched_excess_return",
}
_STAGE3_REGISTRATION_KEYS = {
    "schema_version",
    "event_type",
    "event_sequence",
    "registered_at",
    "experiment_id",
    "family_id",
    "protocol_version",
    "protocol_fingerprint",
    "development_data_fingerprint",
    "candidate_set_fingerprint",
    "config_fingerprint",
    "attempt",
    "registration_type",
    "budget_consumed",
    "candidate_profiles",
    "hypothesis_ids",
}
_STAGE3_COMPLETION_KEYS = {
    "schema_version",
    "event_type",
    "event_sequence",
    "completed_at",
    "experiment_id",
    "family_id",
    "attempt",
    "rank_winner",
    "selected_profile",
    "promoted",
    "winner_holm_adjusted_p_value",
    "winner_reject_incremental_null",
    "holdout_accessed",
    "holdout_metrics_redacted",
    "llm_used",
}
_EXPECTED_STAGE3_PROFILES = {
    "baseline",
    "directional_trend_gate",
    "long_only",
    "short_trend_gate",
    "volume_off",
    "volume_zscore_0",
    "volume_zscore_05",
}
_EXPECTED_STAGE3_HYPOTHESES = {
    "direction_long_only",
    "direction_short_trend",
    "trend_directional",
    "volume_filter_removal",
    "volume_surprise",
}


def primitive_library_rows() -> list[dict[str, Any]]:
    return json.loads(json.dumps(PRIMITIVE_LIBRARY))


def build_discovery_context() -> dict[str, Any]:
    events = read_experiment_ledger(_STAGE3_RESEARCH_LEDGER)
    registration, completion = _validated_stage3_source(events)
    registration_lock = {
        key: registration[key]
        for key in (
            "experiment_id",
            "family_id",
            "protocol_version",
            "protocol_fingerprint",
            "development_data_fingerprint",
            "candidate_set_fingerprint",
            "config_fingerprint",
            "candidate_profiles",
            "hypothesis_ids",
        )
    }
    development_outcome = {
        key: completion[key]
        for key in (
            "rank_winner",
            "selected_profile",
            "promoted",
            "winner_holm_adjusted_p_value",
            "winner_reject_incremental_null",
        )
    }
    source_summary = {
        **registration_lock,
        "prior_candidate_profiles": sorted(registration["candidate_profiles"]),
        "prior_hypothesis_ids": sorted(registration["hypothesis_ids"]),
        "development_only_outcome": development_outcome,
        "source_event_fingerprint": _stable_hash(
            {
                "registration_lock": registration_lock,
                "development_outcome": development_outcome,
            }
        ),
    }
    source_summary.pop("candidate_profiles")
    source_summary.pop("hypothesis_ids")
    context: dict[str, Any] = {
        "schema_version": DISCOVERY_PROTOCOL["schema_version"],
        "discovery_protocol_version": DISCOVERY_PROTOCOL["protocol_version"],
        "discovery_family_id": DISCOVERY_PROTOCOL["family_id"],
        "source_research": source_summary,
        "research_constraints": {
            "frozen_stage_one_parameters": True,
            "previous_factor_family_exhausted": True,
            "free_form_implementation_allowed": False,
            "numeric_parameters_allowed": False,
            "registered_codes_only": True,
            "proposal_card_count": DISCOVERY_PROTOCOL["proposal_card_count"],
            "backtest_authorized": False,
            "statistical_budget_consumed": False,
            "human_approval_required": True,
        },
        "data_permissions": {
            "development_summary": "read_only",
            "historical_holdouts": "blocked",
            "market_data": "not_provided",
            "strategy_execution": "blocked",
        },
        "primitive_library": primitive_library_rows(),
    }
    context["context_fingerprint"] = _stable_hash(context)
    _validate_context(context)
    return context


def build_proposal_prompt() -> str:
    return _render_proposal_prompt(build_discovery_context())


def build_reflection_prompt(proposal_payload: dict[str, Any]) -> str:
    context = build_discovery_context()
    proposal = validate_proposal(proposal_payload)
    return _render_reflection_prompt(context, proposal)


def validate_proposal(payload: dict[str, Any]) -> dict[str, Any]:
    _require_exact_keys(payload, {"schema_version", "llm", "cards"}, "proposal")
    if payload["schema_version"] != DISCOVERY_PROTOCOL["schema_version"]:
        raise ValueError("proposal schema_version does not match discovery protocol")
    llm = _validate_llm_metadata(payload["llm"], "proposal.llm")
    cards = _validate_cards(
        payload["cards"],
        expected_count=int(DISCOVERY_PROTOCOL["proposal_card_count"]),
    )
    return {
        "schema_version": DISCOVERY_PROTOCOL["schema_version"],
        "llm": llm,
        "cards": cards,
    }


def validate_reflection(
    payload: dict[str, Any],
    proposal_payload: dict[str, Any],
) -> dict[str, Any]:
    proposal = validate_proposal(proposal_payload)
    _require_exact_keys(
        payload,
        {"schema_version", "llm", "reviews", "portfolio_assessment"},
        "reflection",
    )
    if payload["schema_version"] != DISCOVERY_PROTOCOL["schema_version"]:
        raise ValueError("reflection schema_version does not match discovery protocol")
    llm = _validate_llm_metadata(payload["llm"], "reflection.llm")
    assessment = _validate_code_list(
        payload["portfolio_assessment"],
        _PORTFOLIO_ASSESSMENTS,
        "reflection.portfolio_assessment",
        minimum=2,
    )
    proposal_by_id = {card["card_id"]: card for card in proposal["cards"]}
    raw_reviews = payload["reviews"]
    if not isinstance(raw_reviews, list):
        raise ValueError("reflection.reviews must be a list")
    reviews = []
    final_cards = []
    seen_ids: set[str] = set()
    for index, raw_review in enumerate(raw_reviews):
        label = f"reflection.reviews[{index}]"
        if not isinstance(raw_review, dict):
            raise ValueError(f"{label} must be an object")
        required = {"card_id", "decision", "issues"}
        allowed = required | {"revised_card"}
        missing = required - set(raw_review)
        extra = set(raw_review) - allowed
        if missing or extra:
            raise ValueError(
                f"{label} has invalid keys: missing={sorted(missing)}, "
                f"extra={sorted(extra)}"
            )
        card_id = str(raw_review["card_id"])
        if card_id not in proposal_by_id:
            raise ValueError(f"{label} references unknown card_id {card_id}")
        if card_id in seen_ids:
            raise ValueError(f"reflection reviews duplicate card_id {card_id}")
        seen_ids.add(card_id)
        decision = str(raw_review["decision"])
        if decision not in _REFLECTION_DECISIONS:
            raise ValueError(f"{label}.decision is not registered")
        issues = _validate_code_list(
            raw_review["issues"],
            _REFLECTION_ISSUES,
            f"{label}.issues",
            minimum=1,
        )
        revised_card = None
        if decision == "retain":
            if issues != ["none"] or "revised_card" in raw_review:
                raise ValueError(f"{label} retain decision must use issues=['none']")
            final_cards.append(proposal_by_id[card_id])
        elif decision == "reject":
            if "none" in issues or "revised_card" in raw_review:
                raise ValueError(f"{label} reject decision cannot include revised_card")
        else:
            if "none" in issues or "revised_card" not in raw_review:
                raise ValueError(f"{label} revise decision requires revised_card")
            revised_card = _validate_card(raw_review["revised_card"], label)
            original = proposal_by_id[card_id]
            if revised_card["card_id"] != card_id:
                raise ValueError(f"{label} revision must keep card_id")
            if revised_card["primitive_id"] != original["primitive_id"]:
                raise ValueError(f"{label} revision must keep primitive_id")
            final_cards.append(revised_card)
        review = {
            "card_id": card_id,
            "decision": decision,
            "issues": issues,
        }
        if revised_card is not None:
            review["revised_card"] = revised_card
        reviews.append(review)

    if seen_ids != set(proposal_by_id):
        missing = sorted(set(proposal_by_id) - seen_ids)
        raise ValueError(f"reflection is missing reviews for: {', '.join(missing)}")
    minimum = int(DISCOVERY_PROTOCOL["minimum_final_cards"])
    maximum = int(DISCOVERY_PROTOCOL["maximum_final_cards"])
    if not minimum <= len(final_cards) <= maximum:
        raise ValueError(
            f"reflection must retain between {minimum} and {maximum} final cards"
        )
    _validate_card_uniqueness(final_cards)
    return {
        "schema_version": DISCOVERY_PROTOCOL["schema_version"],
        "llm": llm,
        "reviews": reviews,
        "portfolio_assessment": assessment,
        "final_cards": final_cards,
    }


def build_hypothesis_batch(
    proposal_payload: dict[str, Any],
    reflection_payload: dict[str, Any],
) -> dict[str, Any]:
    context = build_discovery_context()
    proposal = validate_proposal(proposal_payload)
    reflection = validate_reflection(reflection_payload, proposal_payload)
    protocol_fingerprint = _stable_hash(dict(DISCOVERY_PROTOCOL))
    proposal_fingerprint = _stable_hash(proposal)
    reflection_fingerprint = _stable_hash(reflection)
    identity = {
        "family_id": DISCOVERY_PROTOCOL["family_id"],
        "protocol_fingerprint": protocol_fingerprint,
        "context_fingerprint": context["context_fingerprint"],
        "proposal_fingerprint": proposal_fingerprint,
        "reflection_fingerprint": reflection_fingerprint,
    }
    batch = {
        "schema_version": DISCOVERY_PROTOCOL["schema_version"],
        "batch_id": _stable_hash(identity)[:24],
        "family_id": DISCOVERY_PROTOCOL["family_id"],
        "protocol_version": DISCOVERY_PROTOCOL["protocol_version"],
        "protocol_fingerprint": protocol_fingerprint,
        "context_fingerprint": context["context_fingerprint"],
        "context_snapshot": context,
        "source_experiment_id": context["source_research"]["experiment_id"],
        "proposal_fingerprint": proposal_fingerprint,
        "reflection_fingerprint": reflection_fingerprint,
        "proposal_llm": proposal["llm"],
        "reflection_llm": reflection["llm"],
        "proposal_cards": proposal["cards"],
        "reflection_reviews": reflection["reviews"],
        "portfolio_assessment": reflection["portfolio_assessment"],
        "final_cards": reflection["final_cards"],
        "rejected_card_ids": sorted(
            review["card_id"]
            for review in reflection["reviews"]
            if review["decision"] == "reject"
        ),
        "approval_status": "pending_human_review",
        "llm_used": True,
        "backtest_authorized": False,
        "statistical_budget_consumed": False,
        "holdout_accessed": False,
    }
    validate_hypothesis_batch(batch)
    return batch


def validate_hypothesis_batch(batch: dict[str, Any]) -> None:
    required = {
        "schema_version",
        "batch_id",
        "family_id",
        "protocol_version",
        "protocol_fingerprint",
        "context_fingerprint",
        "context_snapshot",
        "source_experiment_id",
        "proposal_fingerprint",
        "reflection_fingerprint",
        "proposal_llm",
        "reflection_llm",
        "proposal_cards",
        "reflection_reviews",
        "portfolio_assessment",
        "final_cards",
        "rejected_card_ids",
        "approval_status",
        "llm_used",
        "backtest_authorized",
        "statistical_budget_consumed",
        "holdout_accessed",
    }
    _require_exact_keys(batch, required, "hypothesis batch")
    if (
        batch["schema_version"] != DISCOVERY_PROTOCOL["schema_version"]
        or batch["family_id"] != DISCOVERY_PROTOCOL["family_id"]
        or batch["protocol_version"] != DISCOVERY_PROTOCOL["protocol_version"]
    ):
        raise ValueError("hypothesis batch protocol identity is invalid")
    expected_protocol_fingerprint = _stable_hash(dict(DISCOVERY_PROTOCOL))
    if batch["protocol_fingerprint"] != expected_protocol_fingerprint:
        raise ValueError("hypothesis batch protocol fingerprint is invalid")
    if (
        batch["approval_status"] != "pending_human_review"
        or batch["llm_used"] is not True
        or batch["backtest_authorized"] is not False
        or batch["statistical_budget_consumed"] is not False
        or batch["holdout_accessed"] is not False
    ):
        raise ValueError("hypothesis batch permissions are invalid")
    context = batch["context_snapshot"]
    _validate_context(context)
    if context != build_discovery_context():
        raise ValueError(
            "hypothesis batch context is not bound to the canonical stage-three ledger"
        )
    if (
        batch["context_fingerprint"] != context["context_fingerprint"]
        or batch["source_experiment_id"]
        != context["source_research"]["experiment_id"]
    ):
        raise ValueError("hypothesis batch source context is invalid")

    proposal_payload = {
        "schema_version": batch["schema_version"],
        "llm": batch["proposal_llm"],
        "cards": [_raw_card(card) for card in batch["proposal_cards"]],
    }
    proposal = validate_proposal(proposal_payload)
    reflection_payload = {
        "schema_version": batch["schema_version"],
        "llm": batch["reflection_llm"],
        "reviews": [_raw_review(review) for review in batch["reflection_reviews"]],
        "portfolio_assessment": batch["portfolio_assessment"],
    }
    reflection = validate_reflection(reflection_payload, proposal_payload)
    if batch["final_cards"] != reflection["final_cards"]:
        raise ValueError("hypothesis batch final cards do not match reflection")
    rejected_ids = sorted(
        review["card_id"]
        for review in reflection["reviews"]
        if review["decision"] == "reject"
    )
    if batch["rejected_card_ids"] != rejected_ids:
        raise ValueError("hypothesis batch rejected cards do not match reflection")
    proposal_fingerprint = _stable_hash(proposal)
    reflection_fingerprint = _stable_hash(reflection)
    if (
        batch["proposal_fingerprint"] != proposal_fingerprint
        or batch["reflection_fingerprint"] != reflection_fingerprint
    ):
        raise ValueError("hypothesis batch response fingerprints are invalid")
    identity = {
        "family_id": batch["family_id"],
        "protocol_fingerprint": batch["protocol_fingerprint"],
        "context_fingerprint": batch["context_fingerprint"],
        "proposal_fingerprint": batch["proposal_fingerprint"],
        "reflection_fingerprint": batch["reflection_fingerprint"],
    }
    if batch["batch_id"] != _stable_hash(identity)[:24]:
        raise ValueError("hypothesis batch ID does not match its content")


def register_hypothesis_batch(batch: dict[str, Any]) -> dict[str, Any]:
    validate_hypothesis_batch(batch)

    def build_event(events: list[dict[str, Any]]) -> dict[str, Any]:
        cohort = [
            event
            for event in events
            if event.get("event_type") == "hypothesis_batch_registered"
            and event.get("family_id") == batch["family_id"]
            and event.get("context_fingerprint") == batch["context_fingerprint"]
        ]
        conflicts = [
            event for event in cohort if event.get("batch_id") != batch["batch_id"]
        ]
        if conflicts:
            raise ValueError(
                "a discovery batch is already locked for this context; "
                "response shopping is not allowed"
            )
        mismatched = [
            event
            for event in cohort
            if event.get("batch_id") == batch["batch_id"]
            and (
                event.get("protocol_fingerprint")
                != batch["protocol_fingerprint"]
                or event.get("proposal_fingerprint")
                != batch["proposal_fingerprint"]
                or event.get("reflection_fingerprint")
                != batch["reflection_fingerprint"]
            )
        ]
        if mismatched:
            raise ValueError("batch ID does not match the registered discovery batch")
        return {
            "schema_version": batch["schema_version"],
            "event_type": "hypothesis_batch_registered",
            "event_sequence": len(events) + 1,
            "registered_at": _utc_now(),
            "batch_id": batch["batch_id"],
            "family_id": batch["family_id"],
            "protocol_version": batch["protocol_version"],
            "protocol_fingerprint": batch["protocol_fingerprint"],
            "context_fingerprint": batch["context_fingerprint"],
            "source_experiment_id": batch["source_experiment_id"],
            "proposal_fingerprint": batch["proposal_fingerprint"],
            "reflection_fingerprint": batch["reflection_fingerprint"],
            "attempt": len(cohort) + 1,
            "registration_type": "replication" if cohort else "new",
            "discovery_budget_consumed": not cohort,
            "final_card_ids": [
                card["card_id"] for card in batch["final_cards"]
            ],
            "final_primitive_ids": [
                card["primitive_id"] for card in batch["final_cards"]
            ],
            "rejected_card_ids": list(batch["rejected_card_ids"]),
            "proposal_model": (
                f"{batch['proposal_llm']['provider']}/"
                f"{batch['proposal_llm']['model_id']}"
            ),
            "reflection_model": (
                f"{batch['reflection_llm']['provider']}/"
                f"{batch['reflection_llm']['model_id']}"
            ),
            "approval_status": "pending_human_review",
            "llm_used": True,
            "backtest_authorized": False,
            "statistical_budget_consumed": False,
            "holdout_accessed": False,
        }

    return _append_ledger_event(_HYPOTHESIS_DISCOVERY_LEDGER, build_event)


def read_hypothesis_ledger() -> list[dict[str, Any]]:
    if not _HYPOTHESIS_DISCOVERY_LEDGER.exists():
        return []
    with _HYPOTHESIS_DISCOVERY_LEDGER.open("r", encoding="utf-8") as handle:
        return _parse_ledger(handle.read())


def write_preparation_outputs(output_dir: Path) -> None:
    context = build_discovery_context()
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "discovery_context.json", context)
    _write_json(output_dir / "discovery_protocol.json", dict(DISCOVERY_PROTOCOL))
    _write_json(output_dir / "primitive_library.json", primitive_library_rows())
    _write_json(output_dir / "proposal_schema.json", proposal_response_shape())
    (output_dir / "proposal_prompt.md").write_text(
        _render_proposal_prompt(context),
        encoding="utf-8",
    )


def write_reflection_outputs(
    proposal_payload: dict[str, Any],
    output_dir: Path,
) -> None:
    context = build_discovery_context()
    proposal = validate_proposal(proposal_payload)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "validated_proposal.json", proposal)
    _write_json(output_dir / "reflection_schema.json", reflection_response_shape())
    (output_dir / "reflection_prompt.md").write_text(
        _render_reflection_prompt(context, proposal),
        encoding="utf-8",
    )


def write_batch_outputs(
    proposal_payload: dict[str, Any],
    reflection_payload: dict[str, Any],
    batch: dict[str, Any],
    ledger_event: dict[str, Any],
    output_dir: Path,
) -> None:
    proposal = validate_proposal(proposal_payload)
    reflection = validate_reflection(reflection_payload, proposal_payload)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "discovery_context.json", batch["context_snapshot"])
    _write_json(output_dir / "validated_proposal.json", proposal)
    _write_json(output_dir / "validated_reflection.json", reflection)
    _write_json(output_dir / "hypothesis_batch.json", batch)
    _write_json(output_dir / "hypothesis_ledger_event.json", ledger_event)
    (output_dir / "report.md").write_text(
        build_hypothesis_report(batch, ledger_event),
        encoding="utf-8",
    )


def build_hypothesis_report(
    batch: dict[str, Any],
    ledger_event: dict[str, Any],
) -> str:
    validate_hypothesis_batch(batch)
    lines = [
        "# TSLA 因子假设发现：阶段四",
        "",
        "## 边界",
        "",
        "- 本阶段由 LLM 提案并自我反思，但不运行 Backtrader。",
        "- 输入只含阶段三脱敏开发期结论，不含 test/forward 指标。",
        "- LLM 只能选择注册代码，不能提交自由公式、参数或阈值。",
        "- 当前批次等待人工审批，不授权回测，也不消耗统计搜索预算。",
        "",
        "## 批次",
        "",
        f"- Batch ID: `{batch['batch_id']}`",
        f"- Context fingerprint: `{batch['context_fingerprint']}`",
        f"- Registration: `{ledger_event['registration_type']}`",
        f"- Proposal model: `{ledger_event['proposal_model']}`",
        f"- Reflection model: `{ledger_event['reflection_model']}`",
        f"- Approval status: `{batch['approval_status']}`",
        "",
        "## 待审批假设",
        "",
    ]
    for card in batch["final_cards"]:
        lines.extend(
            [
                f"### {card['title']}",
                "",
                f"- Card ID: `{card['card_id']}`",
                f"- Primitive: `{card['primitive_id']}`",
                f"- Role: `{card['role']}`",
                f"- Direction: `{card['direction_scope']}`",
                f"- Horizon bucket: `{card['horizon_bucket']}`",
                f"- Required data: `{', '.join(card['data_columns'])}`",
                f"- Thesis code: `{card['thesis_code']}`",
                f"- Thesis: {card['thesis']}",
                f"- Mechanism code: `{card['mechanism_code']}`",
                f"- Mechanism: {card['mechanism']}",
                f"- Falsification code: `{card['falsification_code']}`",
                f"- Falsification: {card['falsification']}",
                "",
            ]
        )
    rejected = [
        review
        for review in batch["reflection_reviews"]
        if review["decision"] == "reject"
    ]
    lines.extend(["## 反思结果", ""])
    for review in rejected:
        lines.append(
            f"- `{review['card_id']}` rejected: `{', '.join(review['issues'])}`"
        )
    lines.extend(
        [
            f"- Portfolio assessment: `{', '.join(batch['portfolio_assessment'])}`",
            "",
            "## 下一门槛",
            "",
            "人工审批通过后，下一阶段才能为获批卡片定义确定性实现、",
            "注册新的统计家族，并在开发集上运行。当前批次不能直接转成交易信号。",
        ]
    )
    return "\n".join(lines) + "\n"


def proposal_response_shape() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "llm": {
            "provider": "registered identifier",
            "model_id": "registered identifier",
            "run_id": "registered identifier",
        },
        "cards": [
            {
                "card_id": "hyp_unique_slug",
                "primitive_id": "registered primitive_id",
                "role": "role allowed by primitive",
                "direction_scope": "long | short | both",
                "horizon_bucket": "horizon allowed by primitive",
                "thesis_code": "code registered by primitive",
                "mechanism_code": "code registered by primitive",
                "falsification_code": "code registered by primitive",
            }
        ],
    }


def reflection_response_shape() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "llm": {
            "provider": "registered identifier",
            "model_id": "registered identifier",
            "run_id": "registered identifier",
        },
        "reviews": [
            {
                "card_id": "proposal card_id",
                "decision": "retain | revise | reject",
                "issues": sorted(_REFLECTION_ISSUES),
                "revised_card": "registered-code card required only for revise",
            }
        ],
        "portfolio_assessment": sorted(_PORTFOLIO_ASSESSMENTS),
    }


def load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


def _validated_stage3_source(
    events: list[dict[str, Any]],
) -> tuple[dict[str, Any], dict[str, Any]]:
    if not events:
        raise ValueError("stage-three research ledger is empty")
    _reject_unsafe_source_fields(events)
    registrations = [
        event for event in events if event.get("event_type") == "registered"
    ]
    completions = [
        event for event in events if event.get("event_type") == "completed"
    ]
    if not registrations or not completions:
        raise ValueError(
            "stage-three research ledger requires registered and completed events"
        )
    for event in registrations:
        _require_exact_keys(
            event,
            _STAGE3_REGISTRATION_KEYS,
            "stage-three registration",
        )
    for event in completions:
        _require_exact_keys(
            event,
            _STAGE3_COMPLETION_KEYS,
            "stage-three completion",
        )
    experiment_ids = {str(event["experiment_id"]) for event in registrations}
    if len(experiment_ids) != 1:
        raise ValueError("stage-three research ledger must contain one experiment")
    experiment_id = next(iter(experiment_ids))
    matching_completions = [
        event for event in completions if event["experiment_id"] == experiment_id
    ]
    if len(matching_completions) != len(completions):
        raise ValueError("stage-three ledger contains a foreign completion")
    registration = max(
        registrations,
        key=lambda event: int(event["event_sequence"]),
    )
    completion = max(
        matching_completions,
        key=lambda event: int(event["event_sequence"]),
    )
    if (
        registration["family_id"] != "tsla_bollinger_structural_factors_v1"
        or registration["protocol_version"] != "stage3-v1"
        or set(registration["candidate_profiles"]) != _EXPECTED_STAGE3_PROFILES
        or set(registration["hypothesis_ids"]) != _EXPECTED_STAGE3_HYPOTHESES
    ):
        raise ValueError("stage-three source family is not the governed experiment")
    for key in (
        "protocol_fingerprint",
        "development_data_fingerprint",
        "candidate_set_fingerprint",
        "config_fingerprint",
    ):
        if not _SHA256.fullmatch(str(registration[key])):
            raise ValueError(f"stage-three {key} is invalid")
    p_value = float(completion["winner_holm_adjusted_p_value"])
    if (
        not math.isfinite(p_value)
        or not 0.0 <= p_value <= 1.0
        or completion["holdout_metrics_redacted"] is not True
        or completion["llm_used"] is not False
    ):
        raise ValueError("stage-three completion governance fields are invalid")
    return registration, completion


def _validate_context(context: dict[str, Any]) -> None:
    required = {
        "schema_version",
        "discovery_protocol_version",
        "discovery_family_id",
        "source_research",
        "research_constraints",
        "data_permissions",
        "primitive_library",
        "context_fingerprint",
    }
    _require_exact_keys(context, required, "discovery context")
    _reject_unsafe_source_fields(context)
    if (
        context["schema_version"] != DISCOVERY_PROTOCOL["schema_version"]
        or context["discovery_protocol_version"]
        != DISCOVERY_PROTOCOL["protocol_version"]
        or context["discovery_family_id"] != DISCOVERY_PROTOCOL["family_id"]
    ):
        raise ValueError("discovery context protocol identity is invalid")
    source_keys = {
        "experiment_id",
        "family_id",
        "protocol_version",
        "protocol_fingerprint",
        "development_data_fingerprint",
        "candidate_set_fingerprint",
        "config_fingerprint",
        "prior_candidate_profiles",
        "prior_hypothesis_ids",
        "development_only_outcome",
        "source_event_fingerprint",
    }
    source = context["source_research"]
    _require_exact_keys(source, source_keys, "discovery context source")
    outcome_keys = {
        "rank_winner",
        "selected_profile",
        "promoted",
        "winner_holm_adjusted_p_value",
        "winner_reject_incremental_null",
    }
    _require_exact_keys(
        source["development_only_outcome"],
        outcome_keys,
        "discovery development outcome",
    )
    for key in (
        "protocol_fingerprint",
        "development_data_fingerprint",
        "candidate_set_fingerprint",
        "config_fingerprint",
        "source_event_fingerprint",
    ):
        if not _SHA256.fullmatch(str(source[key])):
            raise ValueError(f"discovery context {key} is invalid")
    constraints = context["research_constraints"]
    constraint_keys = {
        "frozen_stage_one_parameters",
        "previous_factor_family_exhausted",
        "free_form_implementation_allowed",
        "numeric_parameters_allowed",
        "registered_codes_only",
        "proposal_card_count",
        "backtest_authorized",
        "statistical_budget_consumed",
        "human_approval_required",
    }
    _require_exact_keys(
        constraints,
        constraint_keys,
        "discovery context constraints",
    )
    if (
        constraints.get("backtest_authorized") is not False
        or constraints.get("statistical_budget_consumed") is not False
        or constraints.get("human_approval_required") is not True
        or constraints.get("registered_codes_only") is not True
        or constraints.get("numeric_parameters_allowed") is not False
        or constraints.get("free_form_implementation_allowed") is not False
    ):
        raise ValueError("discovery context permissions are invalid")
    permissions = context["data_permissions"]
    permission_keys = {
        "development_summary",
        "historical_holdouts",
        "market_data",
        "strategy_execution",
    }
    _require_exact_keys(
        permissions,
        permission_keys,
        "discovery context data permissions",
    )
    if (
        permissions.get("historical_holdouts") != "blocked"
        or permissions.get("market_data") != "not_provided"
        or permissions.get("strategy_execution") != "blocked"
    ):
        raise ValueError("discovery context data permissions are invalid")
    if context["primitive_library"] != primitive_library_rows():
        raise ValueError("discovery context primitive library has drifted")
    fingerprint_payload = dict(context)
    fingerprint = fingerprint_payload.pop("context_fingerprint")
    if fingerprint != _stable_hash(fingerprint_payload):
        raise ValueError("discovery context fingerprint does not match its content")


def _validate_cards(
    raw_cards: Any,
    expected_count: int | None,
) -> list[dict[str, Any]]:
    if not isinstance(raw_cards, list):
        raise ValueError("cards must be a list")
    if expected_count is not None and len(raw_cards) != expected_count:
        raise ValueError(f"proposal must contain exactly {expected_count} cards")
    cards = [
        _validate_card(card, f"cards[{index}]")
        for index, card in enumerate(raw_cards)
    ]
    _validate_card_uniqueness(cards)
    return cards


def _validate_card(raw_card: Any, label: str) -> dict[str, Any]:
    if not isinstance(raw_card, dict):
        raise ValueError(f"{label} must be an object")
    _require_exact_keys(raw_card, _RAW_CARD_KEYS, label)
    card_id = str(raw_card["card_id"])
    if not _CARD_ID.fullmatch(card_id):
        raise ValueError(f"{label}.card_id is invalid")
    primitive_id = str(raw_card["primitive_id"])
    primitive = _PRIMITIVE_BY_ID.get(primitive_id)
    if primitive is None:
        raise ValueError(f"{label}.primitive_id is not registered")
    role = str(raw_card["role"])
    direction_scope = str(raw_card["direction_scope"])
    horizon = str(raw_card["horizon_bucket"])
    if role not in primitive["allowed_roles"]:
        raise ValueError(f"{label}.role is not allowed for {primitive_id}")
    if direction_scope not in _DIRECTION_SCOPES:
        raise ValueError(f"{label}.direction_scope is invalid")
    if horizon not in primitive["allowed_horizons"]:
        raise ValueError(f"{label}.horizon_bucket is not allowed for {primitive_id}")
    for key in ("thesis_code", "mechanism_code", "falsification_code"):
        if raw_card[key] != primitive[key]:
            raise ValueError(f"{label}.{key} is not registered for {primitive_id}")
    return {
        **{key: raw_card[key] for key in _RAW_CARD_KEYS},
        "title": primitive["title"],
        "data_columns": list(primitive["data_columns"]),
        "thesis": primitive["thesis"],
        "mechanism": primitive["mechanism"],
        "falsification": primitive["falsification"],
    }


def _validate_card_uniqueness(cards: list[dict[str, Any]]) -> None:
    card_ids = [card["card_id"] for card in cards]
    primitive_ids = [card["primitive_id"] for card in cards]
    if len(card_ids) != len(set(card_ids)):
        raise ValueError("card_id values must be unique")
    if len(primitive_ids) != len(set(primitive_ids)):
        raise ValueError("proposal cards must use distinct registered primitives")


def _validate_llm_metadata(raw: Any, label: str) -> dict[str, str]:
    if not isinstance(raw, dict):
        raise ValueError(f"{label} must be an object")
    _require_exact_keys(raw, {"provider", "model_id", "run_id"}, label)
    values = {}
    for key in ("provider", "model_id", "run_id"):
        value = raw[key]
        if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
            raise ValueError(f"{label}.{key} is invalid")
        values[key] = value
    return values


def _validate_code_list(
    raw: Any,
    allowed: set[str],
    label: str,
    minimum: int,
) -> list[str]:
    if (
        not isinstance(raw, list)
        or len(raw) < minimum
        or len(raw) != len(set(raw))
        or any(not isinstance(value, str) or value not in allowed for value in raw)
    ):
        raise ValueError(f"{label} contains unregistered codes")
    return list(raw)


def _render_proposal_prompt(context: dict[str, Any]) -> str:
    _validate_context(context)
    return "\n".join(
        [
            "# Stage Four Factor Hypothesis Proposal",
            "",
            "Return JSON only and follow the supplied response shape.",
            "",
            "Rules:",
            "- Propose exactly five cards using five distinct registered primitives.",
            "- Copy thesis, mechanism, and falsification codes from each primitive.",
            "- Do not add narrative, formulas, thresholds, numbers, or parameters.",
            "- Use only registered roles, directions, and horizon buckets.",
            "- Do not infer or request holdout results or run a backtest.",
            "",
            "Response shape:",
            json.dumps(proposal_response_shape(), indent=2, ensure_ascii=False),
            "",
            "Sanitized research context:",
            json.dumps(context, indent=2, sort_keys=True, ensure_ascii=False),
        ]
    )


def _render_reflection_prompt(
    context: dict[str, Any],
    proposal: dict[str, Any],
) -> str:
    _validate_context(context)
    return "\n".join(
        [
            "# Stage Four Factor Hypothesis Reflection",
            "",
            "Return JSON only and follow the supplied response shape.",
            "",
            "Rules:",
            "- Review every card exactly once using registered issue codes.",
            "- Retain between two and four final cards.",
            "- A revision must keep the same card ID and primitive.",
            "- Revised cards may only select registered codes and enum values.",
            "- Do not add narrative, formulas, thresholds, numbers, or parameters.",
            "- Do not access holdouts, run a backtest, or claim performance.",
            "",
            "Response shape:",
            json.dumps(reflection_response_shape(), indent=2, ensure_ascii=False),
            "",
            f"Context fingerprint: `{context['context_fingerprint']}`",
            "",
            "Proposal:",
            json.dumps(proposal, indent=2, sort_keys=True, ensure_ascii=False),
        ]
    )


def _raw_card(card: dict[str, Any]) -> dict[str, Any]:
    return {key: card[key] for key in _RAW_CARD_KEYS}


def _raw_review(review: dict[str, Any]) -> dict[str, Any]:
    raw = {
        "card_id": review["card_id"],
        "decision": review["decision"],
        "issues": list(review["issues"]),
    }
    if "revised_card" in review:
        raw["revised_card"] = _raw_card(review["revised_card"])
    return raw


def _reject_unsafe_source_fields(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).lower()
            if (
                normalized in _FORBIDDEN_SOURCE_KEYS
                or normalized.startswith("test_")
                or normalized.startswith("forward_")
            ):
                raise ValueError(f"source exposes forbidden field: {key}")
            _reject_unsafe_source_fields(item)
    elif isinstance(value, list):
        for item in value:
            _reject_unsafe_source_fields(item)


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
            raise ValueError(
                f"invalid hypothesis ledger JSON on line {line_number}"
            ) from exc
        if not isinstance(event, dict):
            raise ValueError(
                f"invalid hypothesis ledger event on line {line_number}"
            )
        events.append(event)
    return events


def _write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )


def _stable_hash(value: Any) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _utc_now() -> str:
    return datetime.now(UTC).isoformat()
