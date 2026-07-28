import json

import pytest
from typer.testing import CliRunner

from chanback.backtrader_bollinger.hypothesis_discovery import (
    build_discovery_context,
    build_hypothesis_batch,
    read_hypothesis_ledger,
    register_hypothesis_batch,
    validate_proposal,
    validate_reflection,
)
from chanback.cli import app


def _write_stage3_ledger(path, unsafe_field=None):
    registration = {
        "schema_version": 1,
        "event_type": "registered",
        "event_sequence": 1,
        "experiment_id": "stage3-experiment",
        "family_id": "tsla_bollinger_structural_factors_v1",
        "protocol_version": "stage3-v1",
        "protocol_fingerprint": "protocol-fingerprint",
        "development_data_fingerprint": "development-fingerprint",
        "candidate_set_fingerprint": "candidate-fingerprint",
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
        "experiment_id": "stage3-experiment",
        "family_id": "tsla_bollinger_structural_factors_v1",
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


def _proposal():
    return {
        "schema_version": 1,
        "llm": {
            "provider": "openai-codex",
            "model_id": "gpt-five",
            "run_id": "stage-four-proposal",
        },
        "cards": [
            {
                "card_id": "hyp_volatility_state",
                "title": "Lagged volatility exposure state",
                "primitive_id": "realized_volatility_regime",
                "role": "position_sizing",
                "direction_scope": "both",
                "horizon_bucket": "medium",
                "thesis": (
                    "Breakout quality changes when recent realized volatility "
                    "is persistently elevated or compressed."
                ),
                "mechanism": (
                    "A lagged volatility regime can reduce exposure when signal "
                    "noise and clustered risk dominate."
                ),
                "falsification": (
                    "Reject when development robustness does not improve "
                    "relative to the frozen control."
                ),
            },
            {
                "card_id": "hyp_range_expansion",
                "title": "Lagged range expansion confirmation",
                "primitive_id": "true_range_expansion",
                "role": "entry_confirmation",
                "direction_scope": "both",
                "horizon_bucket": "short",
                "thesis": (
                    "Breakouts accompanied by a genuine expansion in traded "
                    "range should persist more reliably."
                ),
                "mechanism": (
                    "Lagged range expansion separates broad price discovery "
                    "from isolated closing price noise."
                ),
                "falsification": (
                    "Reject when development evidence shows no improvement in "
                    "false breakout control."
                ),
            },
            {
                "card_id": "hyp_momentum_persistence",
                "title": "Persistent directional momentum state",
                "primitive_id": "momentum_persistence",
                "role": "entry_confirmation",
                "direction_scope": "both",
                "horizon_bucket": "multi_horizon",
                "thesis": (
                    "Breakouts aligned with persistent lagged momentum should "
                    "carry more directional information."
                ),
                "mechanism": (
                    "Agreement across lagged return horizons distinguishes "
                    "persistent repricing from short lived displacement."
                ),
                "falsification": (
                    "Reject when development robustness fails to improve for "
                    "signals aligned with persistent momentum."
                ),
            },
            {
                "card_id": "hyp_trend_strength",
                "title": "Directional trend strength confirmation",
                "primitive_id": "trend_strength_state",
                "role": "entry_confirmation",
                "direction_scope": "both",
                "horizon_bucket": "medium",
                "thesis": (
                    "Breakout continuation should be stronger when lagged "
                    "directional movement is coherent."
                ),
                "mechanism": (
                    "A lagged trend strength state filters weak directional "
                    "moves without changing the baseline trigger."
                ),
                "falsification": (
                    "Reject when development results do not improve the "
                    "stability of directional breakout outcomes."
                ),
            },
            {
                "card_id": "hyp_drawdown_state",
                "title": "Lagged drawdown regime filter",
                "primitive_id": "drawdown_state",
                "role": "regime_filter",
                "direction_scope": "long",
                "horizon_bucket": "long",
                "thesis": (
                    "Long breakout behavior changes when price remains deeply "
                    "below its lagged rolling peak."
                ),
                "mechanism": (
                    "Drawdown state separates recovery regimes from ordinary "
                    "trend continuation without future information."
                ),
                "falsification": (
                    "Reject when development evidence shows no robust difference "
                    "between drawdown regimes."
                ),
            },
        ],
    }


def _reflection(proposal=None):
    proposal = proposal or _proposal()
    trend = next(
        card for card in proposal["cards"] if card["card_id"] == "hyp_trend_strength"
    )
    revised_trend = {
        **trend,
        "title": "Persistent trend regime state",
        "role": "regime_filter",
        "horizon_bucket": "long",
        "thesis": (
            "Breakout continuation should depend on a persistent lagged "
            "directional regime rather than immediate confirmation."
        ),
        "mechanism": (
            "A broader trend state reduces overlap with the baseline trigger "
            "while preserving a directional mechanism."
        ),
        "falsification": (
            "Reject when development robustness does not differ across the "
            "registered lagged trend states."
        ),
    }
    return {
        "schema_version": 1,
        "llm": {
            "provider": "openai-codex",
            "model_id": "gpt-five",
            "run_id": "stage-four-reflection",
        },
        "reviews": [
            {
                "card_id": "hyp_volatility_state",
                "decision": "retain",
                "issues": ["none"],
                "rationale": (
                    "The mechanism is distinct and can be implemented with "
                    "lagged close data."
                ),
            },
            {
                "card_id": "hyp_range_expansion",
                "decision": "reject",
                "issues": ["scope_overlap", "weak_mechanism"],
                "rationale": (
                    "Range expansion overlaps the existing breakout and risk "
                    "machinery too closely."
                ),
            },
            {
                "card_id": "hyp_momentum_persistence",
                "decision": "retain",
                "issues": ["none"],
                "rationale": (
                    "The multi horizon persistence mechanism is distinct and "
                    "uses only lagged close data."
                ),
            },
            {
                "card_id": "hyp_trend_strength",
                "decision": "revise",
                "issues": ["scope_overlap"],
                "rationale": (
                    "A regime role is cleaner than immediate confirmation and "
                    "reduces overlap with the trigger."
                ),
                "revised_card": revised_trend,
            },
            {
                "card_id": "hyp_drawdown_state",
                "decision": "retain",
                "issues": ["none"],
                "rationale": (
                    "The drawdown regime has a separate economic mechanism and "
                    "clear lagged data requirements."
                ),
            },
        ],
        "portfolio_rationale": (
            "The surviving cards cover volatility exposure, persistent "
            "momentum, broad trend state, and drawdown regime without repeating "
            "the exhausted volume family."
        ),
    }


def test_context_is_redacted_and_cannot_authorize_execution(tmp_path):
    ledger = tmp_path / "stage3.jsonl"
    _write_stage3_ledger(ledger)

    context = build_discovery_context(ledger)
    raw = json.dumps(context, sort_keys=True)

    assert context["source_research"]["experiment_id"] == "stage3-experiment"
    assert context["research_constraints"]["backtest_authorized"] is False
    assert context["research_constraints"]["statistical_budget_consumed"] is False
    assert context["data_permissions"]["historical_holdouts"] == "blocked"
    assert "test_sharpe" not in raw
    assert "forward_return" not in raw


def test_context_rejects_ledger_that_exposes_holdout_metric(tmp_path):
    ledger = tmp_path / "unsafe.jsonl"
    _write_stage3_ledger(ledger, unsafe_field="test_sharpe")

    with pytest.raises(ValueError, match="forbidden field"):
        build_discovery_context(ledger)


def test_proposal_requires_full_registered_non_numeric_card_set():
    proposal = validate_proposal(_proposal())

    assert len(proposal["cards"]) == 5
    assert len({card["primitive_id"] for card in proposal["cards"]}) == 5

    subset = {**_proposal(), "cards": _proposal()["cards"][:-1]}
    with pytest.raises(ValueError, match="exactly"):
        validate_proposal(subset)

    tuned = _proposal()
    tuned["cards"][0]["thesis"] = (
        "Change bb_period to improve the frozen strategy after observing results."
    )
    with pytest.raises(ValueError, match="formula, number, threshold"):
        validate_proposal(tuned)

    spelled_number = _proposal()
    spelled_number["cards"][0]["thesis"] = (
        "Use one hidden setting to improve the frozen strategy after selection."
    )
    with pytest.raises(ValueError, match="formula, number, threshold"):
        validate_proposal(spelled_number)


def test_reflection_reviews_every_card_and_cannot_switch_primitive():
    proposal = _proposal()
    reflection = validate_reflection(_reflection(proposal), proposal)

    assert len(reflection["reviews"]) == 5
    assert len(reflection["final_cards"]) == 4
    assert {
        card["card_id"] for card in reflection["final_cards"]
    } == {
        "hyp_volatility_state",
        "hyp_momentum_persistence",
        "hyp_trend_strength",
        "hyp_drawdown_state",
    }

    switched = _reflection(proposal)
    switched["reviews"][3]["revised_card"]["primitive_id"] = "drawdown_state"
    with pytest.raises(ValueError, match="keep primitive_id"):
        validate_reflection(switched, proposal)


def test_context_and_batch_permissions_cannot_be_tampered(tmp_path):
    stage3 = tmp_path / "stage3.jsonl"
    ledger = tmp_path / "hypotheses.jsonl"
    _write_stage3_ledger(stage3)
    context = build_discovery_context(stage3)
    proposal = _proposal()
    reflection = _reflection(proposal)

    unsafe_context = json.loads(json.dumps(context))
    unsafe_context["research_constraints"]["backtest_authorized"] = True
    with pytest.raises(ValueError, match="permissions"):
        build_hypothesis_batch(unsafe_context, proposal, reflection)

    batch = build_hypothesis_batch(context, proposal, reflection)
    batch["backtest_authorized"] = True
    with pytest.raises(ValueError, match="permissions"):
        register_hypothesis_batch(ledger, batch)


def test_hypothesis_ledger_marks_replication_and_blocks_response_shopping(tmp_path):
    stage3 = tmp_path / "stage3.jsonl"
    ledger = tmp_path / "hypotheses.jsonl"
    _write_stage3_ledger(stage3)
    context = build_discovery_context(stage3)
    proposal = _proposal()
    reflection = _reflection(proposal)
    batch = build_hypothesis_batch(context, proposal, reflection)

    first = register_hypothesis_batch(ledger, batch)
    second = register_hypothesis_batch(ledger, batch)

    assert first["registration_type"] == "new"
    assert first["discovery_budget_consumed"] is True
    assert second["registration_type"] == "replication"
    assert second["discovery_budget_consumed"] is False
    assert first["backtest_authorized"] is False
    assert first["statistical_budget_consumed"] is False
    assert first["proposal_model"] == "openai-codex/gpt-five"
    assert first["reflection_model"] == "openai-codex/gpt-five"

    drifted_reflection = _reflection(proposal)
    drifted_reflection["portfolio_rationale"] += (
        " The altered response attempts another selection."
    )
    drifted = build_hypothesis_batch(context, proposal, drifted_reflection)
    with pytest.raises(ValueError, match="response shopping"):
        register_hypothesis_batch(ledger, drifted)
    assert len(read_hypothesis_ledger(ledger)) == 2


def test_discovery_cli_prepares_reflects_and_registers_without_backtest(tmp_path):
    runner = CliRunner()
    stage3 = tmp_path / "stage3.jsonl"
    proposal_path = tmp_path / "proposal.json"
    reflection_path = tmp_path / "reflection.json"
    preparation = tmp_path / "preparation"
    reflection_out = tmp_path / "reflection-out"
    registered = tmp_path / "registered"
    ledger = tmp_path / "hypotheses.jsonl"
    _write_stage3_ledger(stage3)
    proposal_path.write_text(json.dumps(_proposal()), encoding="utf-8")
    reflection_path.write_text(
        json.dumps(_reflection()),
        encoding="utf-8",
    )

    prepared = runner.invoke(
        app,
        [
            "prepare-backtrader-factor-discovery",
            "--stage3-ledger",
            str(stage3),
            "--out",
            str(preparation),
        ],
    )
    reflected = runner.invoke(
        app,
        [
            "prepare-backtrader-factor-reflection",
            "--stage3-ledger",
            str(stage3),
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
            "--stage3-ledger",
            str(stage3),
            "--proposal",
            str(proposal_path),
            "--reflection",
            str(reflection_path),
            "--ledger",
            str(ledger),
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
    assert (registered / "report.md").exists()
    batch = json.loads(
        (registered / "hypothesis_batch.json").read_text(encoding="utf-8")
    )
    assert batch["approval_status"] == "pending_human_review"
    assert batch["backtest_authorized"] is False
    assert batch["holdout_accessed"] is False
