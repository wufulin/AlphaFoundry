from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any, Callable

from chanback.backtrader_bollinger.governance import read_experiment_ledger

DISCOVERY_PROTOCOL = MappingProxyType(
    {
        "schema_version": 1,
        "protocol_version": "stage4-v1",
        "family_id": "tsla_factor_hypothesis_discovery_v1",
        "proposal_card_count": 5,
        "minimum_final_cards": 2,
        "maximum_final_cards": 4,
        "maximum_batches_per_context": 1,
        "backtest_authorized": False,
        "statistical_budget_consumed": False,
        "human_approval_required": True,
    }
)

PRIMITIVE_LIBRARY = (
    {
        "primitive_id": "realized_volatility_regime",
        "description": "Lagged close-to-close volatility state.",
        "data_columns": ["close"],
        "allowed_roles": ["regime_filter", "position_sizing"],
        "allowed_horizons": ["medium", "long", "multi_horizon"],
    },
    {
        "primitive_id": "true_range_expansion",
        "description": "Lagged true-range expansion relative to its own history.",
        "data_columns": ["high", "low", "close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["short", "medium"],
    },
    {
        "primitive_id": "momentum_persistence",
        "description": "Agreement of lagged returns across registered horizons.",
        "data_columns": ["close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["medium", "long", "multi_horizon"],
    },
    {
        "primitive_id": "trend_strength_state",
        "description": "Lagged directional trend-strength state from OHLC data.",
        "data_columns": ["high", "low", "close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["medium", "long"],
    },
    {
        "primitive_id": "overnight_gap_state",
        "description": "Lagged overnight gap direction and magnitude state.",
        "data_columns": ["open", "close"],
        "allowed_roles": ["entry_confirmation", "regime_filter"],
        "allowed_horizons": ["short", "medium"],
    },
    {
        "primitive_id": "drawdown_state",
        "description": "Lagged drawdown state relative to a rolling price peak.",
        "data_columns": ["close"],
        "allowed_roles": ["regime_filter", "position_sizing"],
        "allowed_horizons": ["medium", "long"],
    },
)

_PRIMITIVE_BY_ID = {
    row["primitive_id"]: row
    for row in PRIMITIVE_LIBRARY
}
_CARD_KEYS = {
    "card_id",
    "title",
    "primitive_id",
    "role",
    "direction_scope",
    "horizon_bucket",
    "thesis",
    "mechanism",
    "falsification",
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
_FORBIDDEN_NARRATIVE = re.compile(
    r"(?i)(bb_period|bb_devfactor|bandwidth_lookback|bandwidth_quantile|"
    r"volume_sma_period|volume_multiplier|volume_zscore_threshold|%b|"
    r"threshold|formula|阈值|公式|\b(?:zero|one|two|three|four|five|six|"
    r"seven|eight|nine|ten|hundred)\b|[<>]=?|==|"
    r"(?<![A-Za-z])\d+(?:\.\d+)?)"
)
_CARD_ID = re.compile(r"^hyp_[a-z][a-z0-9_]{2,48}$")
_FORBIDDEN_LEDGER_KEYS = {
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


def primitive_library_rows() -> list[dict[str, Any]]:
    return [
        {
            **row,
            "data_columns": list(row["data_columns"]),
            "allowed_roles": list(row["allowed_roles"]),
            "allowed_horizons": list(row["allowed_horizons"]),
        }
        for row in PRIMITIVE_LIBRARY
    ]


def build_discovery_context(stage3_ledger_path: Path) -> dict[str, Any]:
    events = read_experiment_ledger(stage3_ledger_path)
    if not events:
        raise ValueError("stage-three research ledger is empty")
    _reject_unsafe_ledger_fields(events)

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
    experiment_ids = {
        str(event.get("experiment_id", ""))
        for event in registrations
        if event.get("experiment_id")
    }
    if len(experiment_ids) != 1:
        raise ValueError("stage-three research ledger must contain one experiment")
    experiment_id = next(iter(experiment_ids))
    if any(
        event.get("experiment_id") != experiment_id
        for event in registrations
    ):
        raise ValueError(
            "stage-three research ledger contains an incomplete registration"
        )
    matching_completions = [
        event
        for event in completions
        if event.get("experiment_id") == experiment_id
    ]
    if not matching_completions:
        raise ValueError("stage-three experiment has no matching completion")
    completion = matching_completions[-1]
    if completion.get("holdout_metrics_redacted") is not True:
        raise ValueError("stage-three completion must redact holdout metrics")
    registration = registrations[-1]

    source_summary = {
        "experiment_id": experiment_id,
        "family_id": registration.get("family_id", ""),
        "protocol_version": registration.get("protocol_version", ""),
        "protocol_fingerprint": registration.get("protocol_fingerprint", ""),
        "development_data_fingerprint": registration.get(
            "development_data_fingerprint", ""
        ),
        "candidate_set_fingerprint": registration.get(
            "candidate_set_fingerprint", ""
        ),
        "prior_candidate_profiles": sorted(
            str(value) for value in registration.get("candidate_profiles", [])
        ),
        "prior_hypothesis_ids": sorted(
            str(value) for value in registration.get("hypothesis_ids", [])
        ),
        "development_only_outcome": {
            "rank_winner": completion.get("rank_winner", ""),
            "selected_profile": completion.get("selected_profile", ""),
            "promoted": bool(completion.get("promoted", False)),
            "winner_holm_adjusted_p_value": float(
                completion.get("winner_holm_adjusted_p_value", 1.0)
            ),
            "winner_reject_incremental_null": bool(
                completion.get("winner_reject_incremental_null", False)
            ),
        },
    }
    context: dict[str, Any] = {
        "schema_version": DISCOVERY_PROTOCOL["schema_version"],
        "discovery_protocol_version": DISCOVERY_PROTOCOL["protocol_version"],
        "discovery_family_id": DISCOVERY_PROTOCOL["family_id"],
        "source_research": source_summary,
        "research_constraints": {
            "frozen_stage_one_parameters": True,
            "previous_factor_family_exhausted": True,
            "arbitrary_formulas_allowed": False,
            "numeric_parameters_allowed": False,
            "registered_primitives_only": True,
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
    return context


def build_proposal_prompt(context: dict[str, Any]) -> str:
    _validate_context(context)
    return "\n".join(
        [
            "# Stage Four Factor Hypothesis Proposal",
            "",
            "You are the proposal pass in a governed factor-discovery loop.",
            "Return JSON only and follow the supplied schema.",
            "",
            "Rules:",
            "- Propose exactly five cards using five distinct registered primitives.",
            "- Do not propose Bollinger parameter changes, formulas, thresholds, or numbers.",
            "- Use only lagged OHLCV information represented by the primitive library.",
            "- Make every thesis causal, falsifiable, and distinct from the exhausted family.",
            "- Do not infer or request test, forward, or other holdout results.",
            "- Do not run a backtest or claim excess return.",
            "",
            "Response schema:",
            json.dumps(proposal_response_schema(), indent=2, ensure_ascii=False),
            "",
            "Sanitized research context:",
            json.dumps(context, indent=2, sort_keys=True, ensure_ascii=False),
        ]
    )


def build_reflection_prompt(
    context: dict[str, Any],
    proposal_payload: dict[str, Any],
) -> str:
    _validate_context(context)
    proposal = validate_proposal(proposal_payload)
    return "\n".join(
        [
            "# Stage Four Factor Hypothesis Reflection",
            "",
            "You are the independent reflection pass for the proposal below.",
            "Return JSON only and follow the supplied schema.",
            "",
            "Rules:",
            "- Review every card exactly once.",
            "- Reject or revise overlap, weak mechanisms, lookahead risk, hidden tuning,",
            "  unavailable data, and claims that are not falsifiable.",
            "- Retain between two and four final cards.",
            "- A revision must keep the same card ID and primitive.",
            "- Do not add formulas, thresholds, numbers, or new primitives.",
            "- Do not access holdouts, run a backtest, or claim performance.",
            "",
            "Response schema:",
            json.dumps(reflection_response_schema(), indent=2, ensure_ascii=False),
            "",
            f"Context fingerprint: `{context['context_fingerprint']}`",
            "",
            "Proposal:",
            json.dumps(proposal, indent=2, sort_keys=True, ensure_ascii=False),
        ]
    )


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
        {"schema_version", "llm", "reviews", "portfolio_rationale"},
        "reflection",
    )
    if payload["schema_version"] != DISCOVERY_PROTOCOL["schema_version"]:
        raise ValueError("reflection schema_version does not match discovery protocol")
    llm = _validate_llm_metadata(payload["llm"], "reflection.llm")
    rationale = _validate_narrative(
        payload["portfolio_rationale"],
        "reflection.portfolio_rationale",
        minimum=24,
        maximum=1000,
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
        required = {"card_id", "decision", "issues", "rationale"}
        allowed = required | {"revised_card"}
        missing = required - set(raw_review)
        extra = set(raw_review) - allowed
        if missing or extra:
            raise ValueError(
                f"{label} has invalid keys: missing={sorted(missing)}, extra={sorted(extra)}"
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
        issues = raw_review["issues"]
        if (
            not isinstance(issues, list)
            or not issues
            or len(issues) != len(set(issues))
            or any(issue not in _REFLECTION_ISSUES for issue in issues)
        ):
            raise ValueError(f"{label}.issues are invalid")
        review_rationale = _validate_narrative(
            raw_review["rationale"],
            f"{label}.rationale",
            minimum=16,
            maximum=600,
        )
        revised_card = None
        if decision == "retain":
            if issues != ["none"] or "revised_card" in raw_review:
                raise ValueError(f"{label} retain decision must use issues=['none']")
            final_cards.append(proposal_by_id[card_id])
        elif decision == "reject":
            if "none" in issues or "revised_card" in raw_review:
                raise ValueError(f"{label} reject decision cannot include a revised card")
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
            "issues": list(issues),
            "rationale": review_rationale,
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
        "portfolio_rationale": rationale,
        "final_cards": final_cards,
    }


def build_hypothesis_batch(
    context: dict[str, Any],
    proposal_payload: dict[str, Any],
    reflection_payload: dict[str, Any],
) -> dict[str, Any]:
    _validate_context(context)
    proposal = validate_proposal(proposal_payload)
    reflection = validate_reflection(reflection_payload, proposal)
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
    batch_id = _stable_hash(identity)[:24]
    rejected_ids = sorted(
        review["card_id"]
        for review in reflection["reviews"]
        if review["decision"] == "reject"
    )
    batch = {
        "schema_version": DISCOVERY_PROTOCOL["schema_version"],
        "batch_id": batch_id,
        "family_id": DISCOVERY_PROTOCOL["family_id"],
        "protocol_version": DISCOVERY_PROTOCOL["protocol_version"],
        "protocol_fingerprint": protocol_fingerprint,
        "context_fingerprint": context["context_fingerprint"],
        "context_snapshot": json.loads(json.dumps(context)),
        "source_experiment_id": context["source_research"]["experiment_id"],
        "proposal_fingerprint": proposal_fingerprint,
        "reflection_fingerprint": reflection_fingerprint,
        "proposal_llm": proposal["llm"],
        "reflection_llm": reflection["llm"],
        "proposal_cards": proposal["cards"],
        "reflection_reviews": reflection["reviews"],
        "portfolio_rationale": reflection["portfolio_rationale"],
        "final_cards": reflection["final_cards"],
        "rejected_card_ids": rejected_ids,
        "approval_status": "pending_human_review",
        "llm_used": True,
        "backtest_authorized": False,
        "statistical_budget_consumed": False,
        "holdout_accessed": False,
    }
    _validate_hypothesis_batch(batch)
    return batch


def register_hypothesis_batch(
    ledger_path: Path,
    batch: dict[str, Any],
) -> dict[str, Any]:
    _validate_hypothesis_batch(batch)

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

    return _append_ledger_event(Path(ledger_path), build_event)


def read_hypothesis_ledger(ledger_path: Path) -> list[dict[str, Any]]:
    path = Path(ledger_path)
    if not path.exists():
        return []
    with path.open("r", encoding="utf-8") as handle:
        return _parse_ledger(handle.read())


def write_preparation_outputs(context: dict[str, Any], output_dir: Path) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "discovery_context.json", context)
    _write_json(output_dir / "discovery_protocol.json", dict(DISCOVERY_PROTOCOL))
    _write_json(output_dir / "primitive_library.json", primitive_library_rows())
    _write_json(output_dir / "proposal_schema.json", proposal_response_schema())
    (output_dir / "proposal_prompt.md").write_text(
        build_proposal_prompt(context),
        encoding="utf-8",
    )


def write_reflection_outputs(
    context: dict[str, Any],
    proposal_payload: dict[str, Any],
    output_dir: Path,
) -> None:
    proposal = validate_proposal(proposal_payload)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "validated_proposal.json", proposal)
    _write_json(output_dir / "reflection_schema.json", reflection_response_schema())
    (output_dir / "reflection_prompt.md").write_text(
        build_reflection_prompt(context, proposal),
        encoding="utf-8",
    )


def write_batch_outputs(
    context: dict[str, Any],
    proposal_payload: dict[str, Any],
    reflection_payload: dict[str, Any],
    batch: dict[str, Any],
    ledger_event: dict[str, Any],
    output_dir: Path,
) -> None:
    proposal = validate_proposal(proposal_payload)
    reflection = validate_reflection(reflection_payload, proposal)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    _write_json(output_dir / "discovery_context.json", context)
    _write_json(output_dir / "validated_proposal.json", proposal)
    _write_json(output_dir / "validated_reflection.json", reflection)
    _write_json(output_dir / "hypothesis_batch.json", batch)
    _write_json(output_dir / "hypothesis_ledger_event.json", ledger_event)
    (output_dir / "report.md").write_text(
        build_hypothesis_report(context, batch, ledger_event),
        encoding="utf-8",
    )


def build_hypothesis_report(
    context: dict[str, Any],
    batch: dict[str, Any],
    ledger_event: dict[str, Any],
) -> str:
    lines = [
        "# TSLA 因子假设发现：阶段四",
        "",
        "## 边界",
        "",
        "- 本阶段由 LLM 提案并自我反思，但不运行 Backtrader。",
        "- 输入只含阶段三脱敏开发期结论，不含 test/forward 指标。",
        "- 不允许修改冻结的布林参数、给出任意公式或数值阈值。",
        "- 当前批次等待人工审批，不授权回测，也不消耗统计搜索预算。",
        "",
        "## 批次",
        "",
        f"- Batch ID: `{batch['batch_id']}`",
        f"- Context fingerprint: `{batch['context_fingerprint']}`",
        f"- Registration: `{ledger_event['registration_type']}`",
        f"- Proposal model: `{batch['proposal_llm']['provider']}/{batch['proposal_llm']['model_id']}`",
        f"- Reflection model: `{batch['reflection_llm']['provider']}/{batch['reflection_llm']['model_id']}`",
        f"- Approval status: `{batch['approval_status']}`",
        "",
        "## 待审批假设",
        "",
    ]
    for card in batch["final_cards"]:
        primitive = _PRIMITIVE_BY_ID[card["primitive_id"]]
        lines.extend(
            [
                f"### {card['title']}",
                "",
                f"- Card ID: `{card['card_id']}`",
                f"- Primitive: `{card['primitive_id']}`",
                f"- Role: `{card['role']}`",
                f"- Direction: `{card['direction_scope']}`",
                f"- Horizon bucket: `{card['horizon_bucket']}`",
                f"- Required data: `{', '.join(primitive['data_columns'])}`",
                f"- Thesis: {card['thesis']}",
                f"- Mechanism: {card['mechanism']}",
                f"- Falsification: {card['falsification']}",
                "",
            ]
        )
    lines.extend(
        [
            "## 反思结果",
            "",
            f"- Rejected cards: `{', '.join(batch['rejected_card_ids']) or 'none'}`",
            f"- Portfolio rationale: {batch['portfolio_rationale']}",
            "",
            "## 下一门槛",
            "",
            "人工审批通过后，下一阶段才能为获批卡片定义确定性实现、",
            "注册新的统计家族，并在开发集上运行。当前批次不能直接转成交易信号。",
        ]
    )
    return "\n".join(lines) + "\n"


def proposal_response_schema() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "llm": {
            "provider": "non-empty string",
            "model_id": "non-empty string",
            "run_id": "non-empty string",
        },
        "cards": [
            {
                "card_id": "hyp_unique_slug",
                "title": "narrative without numbers",
                "primitive_id": "registered primitive_id",
                "role": "role allowed by primitive",
                "direction_scope": "long | short | both",
                "horizon_bucket": "horizon allowed by primitive",
                "thesis": "causal and falsifiable narrative",
                "mechanism": "mechanism narrative",
                "falsification": "development-only rejection condition",
            }
        ],
    }


def reflection_response_schema() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "llm": {
            "provider": "non-empty string",
            "model_id": "non-empty string",
            "run_id": "non-empty string",
        },
        "reviews": [
            {
                "card_id": "proposal card_id",
                "decision": "retain | revise | reject",
                "issues": sorted(_REFLECTION_ISSUES),
                "rationale": "critical narrative",
                "revised_card": "required only for revise",
            }
        ],
        "portfolio_rationale": "why the surviving cards are distinct",
    }


def load_json_object(path: Path) -> dict[str, Any]:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value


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
    if context["schema_version"] != DISCOVERY_PROTOCOL["schema_version"]:
        raise ValueError("discovery context schema_version is invalid")
    if context["discovery_protocol_version"] != DISCOVERY_PROTOCOL["protocol_version"]:
        raise ValueError("discovery context protocol_version is invalid")
    if context["discovery_family_id"] != DISCOVERY_PROTOCOL["family_id"]:
        raise ValueError("discovery context family_id is invalid")
    constraints = context["research_constraints"]
    if (
        not isinstance(constraints, dict)
        or constraints.get("backtest_authorized") is not False
        or constraints.get("statistical_budget_consumed") is not False
        or constraints.get("human_approval_required") is not True
        or constraints.get("registered_primitives_only") is not True
        or constraints.get("numeric_parameters_allowed") is not False
        or constraints.get("arbitrary_formulas_allowed") is not False
    ):
        raise ValueError("discovery context permissions are invalid")
    permissions = context["data_permissions"]
    if (
        not isinstance(permissions, dict)
        or permissions.get("historical_holdouts") != "blocked"
        or permissions.get("market_data") != "not_provided"
        or permissions.get("strategy_execution") != "blocked"
    ):
        raise ValueError("discovery context data permissions are invalid")
    if context["primitive_library"] != primitive_library_rows():
        raise ValueError("discovery context primitive library has drifted")
    source = context["source_research"]
    if not isinstance(source, dict) or not source.get("experiment_id"):
        raise ValueError("discovery context source experiment is invalid")
    fingerprint_payload = dict(context)
    fingerprint = fingerprint_payload.pop("context_fingerprint")
    if fingerprint != _stable_hash(fingerprint_payload):
        raise ValueError("discovery context fingerprint does not match its content")


def _validate_hypothesis_batch(batch: dict[str, Any]) -> None:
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
        "portfolio_rationale",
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
    if (
        batch["context_fingerprint"] != context["context_fingerprint"]
        or batch["source_experiment_id"]
        != context["source_research"]["experiment_id"]
    ):
        raise ValueError("hypothesis batch source context is invalid")

    proposal_payload = {
        "schema_version": batch["schema_version"],
        "llm": batch["proposal_llm"],
        "cards": batch["proposal_cards"],
    }
    proposal = validate_proposal(proposal_payload)
    reflection_payload = {
        "schema_version": batch["schema_version"],
        "llm": batch["reflection_llm"],
        "reviews": batch["reflection_reviews"],
        "portfolio_rationale": batch["portfolio_rationale"],
    }
    reflection = validate_reflection(reflection_payload, proposal)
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
    _require_exact_keys(raw_card, _CARD_KEYS, label)
    card_id = str(raw_card["card_id"])
    if not _CARD_ID.fullmatch(card_id):
        raise ValueError(f"{label}.card_id is invalid")
    primitive_id = str(raw_card["primitive_id"])
    primitive = _PRIMITIVE_BY_ID.get(primitive_id)
    if primitive is None:
        raise ValueError(f"{label}.primitive_id is not registered")
    role = str(raw_card["role"])
    if role not in primitive["allowed_roles"]:
        raise ValueError(f"{label}.role is not allowed for {primitive_id}")
    direction_scope = str(raw_card["direction_scope"])
    if direction_scope not in _DIRECTION_SCOPES:
        raise ValueError(f"{label}.direction_scope is invalid")
    horizon = str(raw_card["horizon_bucket"])
    if horizon not in primitive["allowed_horizons"]:
        raise ValueError(f"{label}.horizon_bucket is not allowed for {primitive_id}")
    return {
        "card_id": card_id,
        "title": _validate_narrative(
            raw_card["title"], f"{label}.title", minimum=8, maximum=100
        ),
        "primitive_id": primitive_id,
        "role": role,
        "direction_scope": direction_scope,
        "horizon_bucket": horizon,
        "thesis": _validate_narrative(
            raw_card["thesis"], f"{label}.thesis", minimum=24, maximum=600
        ),
        "mechanism": _validate_narrative(
            raw_card["mechanism"], f"{label}.mechanism", minimum=24, maximum=600
        ),
        "falsification": _validate_narrative(
            raw_card["falsification"],
            f"{label}.falsification",
            minimum=24,
            maximum=600,
        ),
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
    return {
        key: _validate_identifier(raw[key], f"{label}.{key}")
        for key in ("provider", "model_id", "run_id")
    }


def _validate_identifier(value: Any, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    normalized = value.strip()
    if not normalized or len(normalized) > 120 or any(
        character in normalized for character in "\r\n"
    ):
        raise ValueError(f"{label} is invalid")
    return normalized


def _validate_narrative(
    value: Any,
    label: str,
    minimum: int,
    maximum: int,
) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a string")
    normalized = " ".join(value.split())
    if not minimum <= len(normalized) <= maximum:
        raise ValueError(f"{label} length must be between {minimum} and {maximum}")
    if _FORBIDDEN_NARRATIVE.search(normalized):
        raise ValueError(
            f"{label} contains a formula, number, threshold, or frozen parameter"
        )
    return normalized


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
            f"{label} has invalid keys: missing={sorted(missing)}, extra={sorted(extra)}"
        )


def _reject_unsafe_ledger_fields(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).lower()
            if (
                normalized in _FORBIDDEN_LEDGER_KEYS
                or normalized.startswith("test_")
                or normalized.startswith("forward_")
            ):
                raise ValueError(
                    f"stage-three ledger exposes forbidden field: {key}"
                )
            _reject_unsafe_ledger_fields(item)
    elif isinstance(value, list):
        for item in value:
            _reject_unsafe_ledger_fields(item)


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
