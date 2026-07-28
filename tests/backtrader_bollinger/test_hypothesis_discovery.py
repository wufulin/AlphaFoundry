import inspect
import json
from copy import deepcopy
from pathlib import Path

import pytest
from typer.testing import CliRunner

import chanback.backtrader_bollinger.hypothesis_discovery as discovery
from chanback.cli import app


def _write_stage3_ledger(path, unsafe_field=None):
    registration = {
        "schema_version": 1,
        "event_type": "registered",
        "event_sequence": 1,
        "registered_at": "2026-07-28T00:00:00+00:00",
        "experiment_id": "stage3-experiment",
        "family_id": "tsla_bollinger_structural_factors_v1",
        "protocol_version": "stage3-v1",
        "protocol_fingerprint": "a" * 64,
        "development_data_fingerprint": "b" * 64,
        "candidate_set_fingerprint": "c" * 64,
        "config_fingerprint": "d" * 64,
        "attempt": 1,
        "registration_type": "new",
        "budget_consumed": True,
        "candidate_profiles": [
            "baseline",
            "directional_trend_gate",
            "long_only",
            "short_trend_gate",
            "volume_off",
            "volume_zscore_0",
            "volume_zscore_05",
        ],
        "hypothesis_ids": [
            "direction_long_only",
            "direction_short_trend",
            "trend_directional",
            "volume_filter_removal",
            "volume_surprise",
        ],
    }
    completion = {
        "schema_version": 1,
        "event_type": "completed",
        "event_sequence": 2,
        "completed_at": "2026-07-28T00:01:00+00:00",
        "experiment_id": "stage3-experiment",
        "family_id": "tsla_bollinger_structural_factors_v1",
        "attempt": 1,
        "rank_winner": "volume_zscore_05",
        "selected_profile": "baseline",
        "promoted": False,
        "winner_holm_adjusted_p_value": 1.0,
        "winner_reject_incremental_null": False,
        "holdout_accessed": True,
        "holdout_metrics_redacted": True,
        "llm_used": False,
    }
    if unsafe_field:
        completion[unsafe_field] = 0.5
    path.write_text(
        "\n".join(
            json.dumps(event, sort_keys=True)
            for event in (registration, completion)
        )
        + "\n",
        encoding="utf-8",
    )


@pytest.fixture
def canonical_ledgers(tmp_path, monkeypatch):
    stage3 = tmp_path / "backtrader_bollinger_factors.jsonl"
    hypotheses = tmp_path / "backtrader_factor_hypotheses.jsonl"
    _write_stage3_ledger(stage3)
    monkeypatch.setattr(discovery, "_STAGE3_RESEARCH_LEDGER", stage3)
    monkeypatch.setattr(discovery, "_HYPOTHESIS_DISCOVERY_LEDGER", hypotheses)
    return stage3, hypotheses


def _card(card_id, primitive_id, role, direction_scope, horizon_bucket):
    primitive = next(
        row
        for row in discovery.primitive_library_rows()
        if row["primitive_id"] == primitive_id
    )
    return {
        "card_id": card_id,
        "primitive_id": primitive_id,
        "role": role,
        "direction_scope": direction_scope,
        "horizon_bucket": horizon_bucket,
        "thesis_code": primitive["thesis_code"],
        "mechanism_code": primitive["mechanism_code"],
        "falsification_code": primitive["falsification_code"],
    }


def _proposal():
    return {
        "schema_version": 1,
        "llm": {
            "provider": "openai-codex",
            "model_id": "gpt-5.6",
            "run_id": "stage4-v2-proposal",
        },
        "cards": [
            _card(
                "hyp_volatility_state",
                "realized_volatility_regime",
                "position_sizing",
                "both",
                "medium",
            ),
            _card(
                "hyp_range_expansion",
                "true_range_expansion",
                "entry_confirmation",
                "both",
                "short",
            ),
            _card(
                "hyp_momentum_persistence",
                "momentum_persistence",
                "entry_confirmation",
                "both",
                "multi_horizon",
            ),
            _card(
                "hyp_trend_strength",
                "trend_strength_state",
                "entry_confirmation",
                "both",
                "medium",
            ),
            _card(
                "hyp_drawdown_state",
                "drawdown_state",
                "regime_filter",
                "long",
                "long",
            ),
        ],
    }


def _reflection():
    return {
        "schema_version": 1,
        "llm": {
            "provider": "openai-codex",
            "model_id": "gpt-5.6",
            "run_id": "stage4-v2-reflection",
        },
        "reviews": [
            {
                "card_id": "hyp_volatility_state",
                "decision": "retain",
                "issues": ["none"],
            },
            {
                "card_id": "hyp_range_expansion",
                "decision": "reject",
                "issues": ["scope_overlap", "weak_mechanism"],
            },
            {
                "card_id": "hyp_momentum_persistence",
                "decision": "retain",
                "issues": ["none"],
            },
            {
                "card_id": "hyp_trend_strength",
                "decision": "reject",
                "issues": ["duplicate", "scope_overlap"],
            },
            {
                "card_id": "hyp_drawdown_state",
                "decision": "retain",
                "issues": ["none"],
            },
        ],
        "portfolio_assessment": [
            "primitive_diversity",
            "role_diversity",
            "lagged_data_only",
            "exhausted_family_avoided",
            "implementation_overlap_reduced",
        ],
    }


def test_context_is_canonical_redacted_and_has_no_path_override(
    canonical_ledgers,
):
    context = discovery.build_discovery_context()
    raw = json.dumps(context, sort_keys=True)

    assert context["source_research"]["experiment_id"] == "stage3-experiment"
    assert context["research_constraints"]["backtest_authorized"] is False
    assert context["research_constraints"]["registered_codes_only"] is True
    assert context["data_permissions"]["historical_holdouts"] == "blocked"
    assert "test_sharpe" not in raw
    assert "forward_return" not in raw
    assert not inspect.signature(
        discovery.build_discovery_context
    ).parameters
    assert list(
        inspect.signature(discovery.register_hypothesis_batch).parameters
    ) == ["batch"]


def test_context_rejects_unsafe_or_non_governed_stage3_source(
    tmp_path,
    monkeypatch,
):
    unsafe = tmp_path / "unsafe.jsonl"
    _write_stage3_ledger(unsafe, unsafe_field="test_sharpe")
    monkeypatch.setattr(discovery, "_STAGE3_RESEARCH_LEDGER", unsafe)
    with pytest.raises(ValueError, match="forbidden field"):
        discovery.build_discovery_context()

    malformed = tmp_path / "malformed.jsonl"
    _write_stage3_ledger(malformed)
    events = [
        json.loads(line)
        for line in malformed.read_text(encoding="utf-8").splitlines()
    ]
    events[0].pop("config_fingerprint")
    malformed.write_text(
        "\n".join(json.dumps(event) for event in events) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(discovery, "_STAGE3_RESEARCH_LEDGER", malformed)
    with pytest.raises(ValueError, match="invalid keys"):
        discovery.build_discovery_context()


def test_proposal_accepts_only_registered_structured_concepts():
    proposal = discovery.validate_proposal(_proposal())

    assert len(proposal["cards"]) == 5
    assert len({card["primitive_id"] for card in proposal["cards"]}) == 5
    assert proposal["cards"][0]["thesis"].startswith("Breakout quality")

    subset = deepcopy(_proposal())
    subset["cards"].pop()
    with pytest.raises(ValueError, match="exactly"):
        discovery.validate_proposal(subset)

    narrative = deepcopy(_proposal())
    narrative["cards"][0]["thesis"] = "Use eleven periods."
    with pytest.raises(ValueError, match="invalid keys"):
        discovery.validate_proposal(narrative)

    unregistered = deepcopy(_proposal())
    unregistered["cards"][0]["thesis_code"] = "fit_bb_period_formula"
    with pytest.raises(ValueError, match="not registered"):
        discovery.validate_proposal(unregistered)


def test_reflection_reviews_every_card_without_free_narrative_or_primitive_switch():
    proposal = _proposal()
    reflection = discovery.validate_reflection(_reflection(), proposal)

    assert len(reflection["reviews"]) == 5
    assert {
        card["card_id"] for card in reflection["final_cards"]
    } == {
        "hyp_volatility_state",
        "hyp_momentum_persistence",
        "hyp_drawdown_state",
    }

    narrative = deepcopy(_reflection())
    narrative["reviews"][0]["rationale"] = "Looks promising."
    with pytest.raises(ValueError, match="invalid keys"):
        discovery.validate_reflection(narrative, proposal)

    switched = deepcopy(_reflection())
    switched["reviews"][3] = {
        "card_id": "hyp_trend_strength",
        "decision": "revise",
        "issues": ["scope_overlap"],
        "revised_card": _card(
            "hyp_trend_strength",
            "drawdown_state",
            "regime_filter",
            "long",
            "long",
        ),
    }
    with pytest.raises(ValueError, match="keep primitive_id"):
        discovery.validate_reflection(switched, proposal)


def test_batch_is_bound_to_canonical_context_and_keeps_permissions_closed(
    canonical_ledgers,
):
    batch = discovery.build_hypothesis_batch(_proposal(), _reflection())

    unsafe = deepcopy(batch)
    unsafe["backtest_authorized"] = True
    with pytest.raises(ValueError, match="permissions"):
        discovery.validate_hypothesis_batch(unsafe)

    forged = deepcopy(batch)
    forged_context = forged["context_snapshot"]
    forged_context["source_research"]["development_only_outcome"][
        "rank_winner"
    ] = "baseline"
    fingerprint_payload = deepcopy(forged_context)
    fingerprint_payload.pop("context_fingerprint")
    forged_context["context_fingerprint"] = discovery._stable_hash(
        fingerprint_payload
    )
    forged["context_fingerprint"] = forged_context["context_fingerprint"]
    identity = {
        "family_id": forged["family_id"],
        "protocol_fingerprint": forged["protocol_fingerprint"],
        "context_fingerprint": forged["context_fingerprint"],
        "proposal_fingerprint": forged["proposal_fingerprint"],
        "reflection_fingerprint": forged["reflection_fingerprint"],
    }
    forged["batch_id"] = discovery._stable_hash(identity)[:24]
    with pytest.raises(ValueError, match="canonical stage-three ledger"):
        discovery.validate_hypothesis_batch(forged)


def test_canonical_ledger_marks_replication_and_blocks_response_shopping(
    canonical_ledgers,
):
    _, ledger = canonical_ledgers
    proposal = _proposal()
    batch = discovery.build_hypothesis_batch(proposal, _reflection())

    first = discovery.register_hypothesis_batch(batch)
    second = discovery.register_hypothesis_batch(batch)

    assert first["registration_type"] == "new"
    assert first["discovery_budget_consumed"] is True
    assert second["registration_type"] == "replication"
    assert second["discovery_budget_consumed"] is False
    assert first["backtest_authorized"] is False
    assert first["statistical_budget_consumed"] is False
    assert first["proposal_model"] == "openai-codex/gpt-5.6"
    assert first["reflection_model"] == "openai-codex/gpt-5.6"

    drifted_reflection = deepcopy(_reflection())
    drifted_reflection["reviews"][1] = {
        "card_id": "hyp_range_expansion",
        "decision": "retain",
        "issues": ["none"],
    }
    drifted_reflection["reviews"][2] = {
        "card_id": "hyp_momentum_persistence",
        "decision": "reject",
        "issues": ["scope_overlap"],
    }
    drifted = discovery.build_hypothesis_batch(
        proposal,
        drifted_reflection,
    )
    with pytest.raises(ValueError, match="response shopping"):
        discovery.register_hypothesis_batch(drifted)
    assert len(discovery.read_hypothesis_ledger()) == 2
    assert ledger.exists()


def test_discovery_cli_uses_canonical_sources_and_never_runs_backtest(
    canonical_ledgers,
    tmp_path,
):
    runner = CliRunner()
    proposal_path = tmp_path / "proposal.json"
    reflection_path = tmp_path / "reflection.json"
    preparation = tmp_path / "preparation"
    reflection_out = tmp_path / "reflection-out"
    registered = tmp_path / "registered"
    proposal_path.write_text(json.dumps(_proposal()), encoding="utf-8")
    reflection_path.write_text(json.dumps(_reflection()), encoding="utf-8")

    prepared = runner.invoke(
        app,
        [
            "prepare-backtrader-factor-discovery",
            "--out",
            str(preparation),
        ],
    )
    reflected = runner.invoke(
        app,
        [
            "prepare-backtrader-factor-reflection",
            "--proposal",
            str(proposal_path),
            "--out",
            str(reflection_out),
        ],
    )
    result = runner.invoke(
        app,
        [
            "register-backtrader-factor-discovery",
            "--proposal",
            str(proposal_path),
            "--reflection",
            str(reflection_path),
            "--out",
            str(registered),
        ],
    )

    assert prepared.exit_code == 0, prepared.output
    assert reflected.exit_code == 0, reflected.output
    assert result.exit_code == 0, result.output
    assert "backtest_authorized=False" in result.output
    assert (preparation / "proposal_prompt.md").exists()
    assert (reflection_out / "reflection_prompt.md").exists()
    assert (registered / "hypothesis_batch.json").exists()
    batch = json.loads(
        (registered / "hypothesis_batch.json").read_text(encoding="utf-8")
    )
    assert batch["approval_status"] == "pending_human_review"
    assert batch["backtest_authorized"] is False
    assert batch["holdout_accessed"] is False

    alternate_source = runner.invoke(
        app,
        [
            "prepare-backtrader-factor-discovery",
            "--stage3-ledger",
            str(tmp_path / "alternate.jsonl"),
        ],
    )
    alternate_ledger = runner.invoke(
        app,
        [
            "register-backtrader-factor-discovery",
            "--proposal",
            str(proposal_path),
            "--reflection",
            str(reflection_path),
            "--ledger",
            str(tmp_path / "alternate.jsonl"),
        ],
    )
    assert alternate_source.exit_code != 0
    assert alternate_ledger.exit_code != 0


def test_tracked_stage4_evidence_replays_against_its_source_context(
    tmp_path,
    monkeypatch,
):
    root = Path(__file__).resolve().parents[2]
    proposal = json.loads(
        (root / "docs/research/tsla_stage4_llm_proposal.json").read_text(
            encoding="utf-8"
        )
    )
    reflection = json.loads(
        (root / "docs/research/tsla_stage4_llm_reflection.json").read_text(
            encoding="utf-8"
        )
    )
    batch = json.loads(
        (root / "docs/research/tsla_stage4_llm_batch.json").read_text(
            encoding="utf-8"
        )
    )
    source = batch["context_snapshot"]["source_research"]
    outcome = source["development_only_outcome"]
    stage3 = tmp_path / "formal-stage3.jsonl"
    events = [
        {
            "schema_version": 1,
            "event_type": "registered",
            "event_sequence": 1,
            "registered_at": "2026-07-28T00:00:00+00:00",
            "experiment_id": source["experiment_id"],
            "family_id": source["family_id"],
            "protocol_version": source["protocol_version"],
            "protocol_fingerprint": source["protocol_fingerprint"],
            "development_data_fingerprint": source[
                "development_data_fingerprint"
            ],
            "candidate_set_fingerprint": source[
                "candidate_set_fingerprint"
            ],
            "config_fingerprint": source["config_fingerprint"],
            "attempt": 1,
            "registration_type": "new",
            "budget_consumed": True,
            "candidate_profiles": source["prior_candidate_profiles"],
            "hypothesis_ids": source["prior_hypothesis_ids"],
        },
        {
            "schema_version": 1,
            "event_type": "completed",
            "event_sequence": 2,
            "completed_at": "2026-07-28T00:01:00+00:00",
            "experiment_id": source["experiment_id"],
            "family_id": source["family_id"],
            "attempt": 1,
            **outcome,
            "holdout_accessed": True,
            "holdout_metrics_redacted": True,
            "llm_used": False,
        },
    ]
    stage3.write_text(
        "\n".join(json.dumps(event, sort_keys=True) for event in events) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(discovery, "_STAGE3_RESEARCH_LEDGER", stage3)
    monkeypatch.setattr(
        discovery,
        "_HYPOTHESIS_DISCOVERY_LEDGER",
        tmp_path / "stage4.jsonl",
    )

    validated_proposal = discovery.validate_proposal(proposal)
    validated_reflection = discovery.validate_reflection(
        reflection,
        proposal,
    )
    discovery.validate_hypothesis_batch(batch)

    assert batch["batch_id"] == "5704a63b9986105e9c302274"
    assert len(validated_proposal["cards"]) == 5
    assert len(validated_reflection["final_cards"]) == 3
    assert batch["backtest_authorized"] is False
