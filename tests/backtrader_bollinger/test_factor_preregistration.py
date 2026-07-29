import inspect
import json
from copy import deepcopy
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

import chanback.backtrader_bollinger.factor_preregistration as prereg
import chanback.backtrader_bollinger.hypothesis_discovery as discovery
from chanback.backtrader_bollinger.approved_factors import (
    APPROVED_CARD_IDS,
    COMMON_WARMUP_BARS,
    REGISTERED_CANDIDATE_IDS,
    compute_approved_factor_frame,
    evaluate_candidate_policy,
    implementation_spec_rows,
)
from chanback.cli import app


def _bars(count=400):
    indexes = np.arange(count, dtype=float)
    closes = 100.0 * np.exp(
        0.0008 * indexes + 0.018 * np.sin(indexes / 7.0)
    )
    return pd.DataFrame(
        {
            "ts": pd.date_range(
                "2015-01-02",
                periods=count,
                freq="B",
                tz="UTC",
            ),
            "close": closes,
        }
    )


def _load_tracked_batch():
    root = Path(__file__).resolve().parents[2]
    return json.loads(
        (root / "docs/research/tsla_stage4_llm_batch.json").read_text(
            encoding="utf-8"
        )
    )


def _write_stage3_source(path, batch):
    source = batch["context_snapshot"]["source_research"]
    outcome = source["development_only_outcome"]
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
    path.write_text(
        "\n".join(json.dumps(event, sort_keys=True) for event in events) + "\n",
        encoding="utf-8",
    )


def _write_stage4_source(path, batch, extra=None):
    event = {
        "schema_version": batch["schema_version"],
        "event_type": "hypothesis_batch_registered",
        "event_sequence": 1,
        "registered_at": "2026-07-28T00:02:00+00:00",
        "batch_id": batch["batch_id"],
        "family_id": batch["family_id"],
        "protocol_version": batch["protocol_version"],
        "protocol_fingerprint": batch["protocol_fingerprint"],
        "context_fingerprint": batch["context_fingerprint"],
        "source_experiment_id": batch["source_experiment_id"],
        "proposal_fingerprint": batch["proposal_fingerprint"],
        "reflection_fingerprint": batch["reflection_fingerprint"],
        "attempt": 1,
        "registration_type": "new",
        "discovery_budget_consumed": True,
        "final_card_ids": [
            card["card_id"] for card in batch["final_cards"]
        ],
        "final_primitive_ids": [
            card["primitive_id"] for card in batch["final_cards"]
        ],
        "rejected_card_ids": batch["rejected_card_ids"],
        "proposal_model": (
            f"{batch['proposal_llm']['provider']}/"
            f"{batch['proposal_llm']['model_id']}"
        ),
        "reflection_model": (
            f"{batch['reflection_llm']['provider']}/"
            f"{batch['reflection_llm']['model_id']}"
        ),
        "approval_status": batch["approval_status"],
        "llm_used": batch["llm_used"],
        "backtest_authorized": batch["backtest_authorized"],
        "statistical_budget_consumed": batch[
            "statistical_budget_consumed"
        ],
        "holdout_accessed": batch["holdout_accessed"],
    }
    if extra:
        event.update(extra)
    path.write_text(
        json.dumps(event, sort_keys=True) + "\n",
        encoding="utf-8",
    )


@pytest.fixture
def governed_source(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    batch_path = root / "docs/research/tsla_stage4_llm_batch.json"
    batch = _load_tracked_batch()
    stage3 = tmp_path / "stage3.jsonl"
    stage4 = tmp_path / "stage4.jsonl"
    stage5 = tmp_path / "stage5.jsonl"
    _write_stage3_source(stage3, batch)
    _write_stage4_source(stage4, batch)
    monkeypatch.setattr(discovery, "_STAGE3_RESEARCH_LEDGER", stage3)
    monkeypatch.setattr(prereg, "_SOURCE_BATCH_PATH", batch_path)
    monkeypatch.setattr(prereg, "_SOURCE_HYPOTHESIS_LEDGER", stage4)
    monkeypatch.setattr(prereg, "_PREREGISTRATION_LEDGER", stage5)
    return batch, stage3, stage4, stage5


def test_approved_factor_specs_match_all_human_approved_cards():
    specs = implementation_spec_rows()

    assert tuple(row["card_id"] for row in specs) == APPROVED_CARD_IDS
    assert all(row["timing"] == "close[t-1] and earlier" for row in specs)
    assert all("future" not in json.dumps(row).lower() for row in specs)
    assert COMMON_WARMUP_BARS == 253


def test_factor_frame_uses_only_previous_bar_and_earlier():
    bars = _bars()
    original = compute_approved_factor_frame(bars)
    target = 300
    mutated_bars = bars.copy()
    mutated_bars.loc[target:, "close"] *= 3.0
    mutated = compute_approved_factor_frame(mutated_bars)
    factor_columns = [
        column for column in original.columns if column != "ts"
    ]

    pd.testing.assert_series_equal(
        original.loc[target, factor_columns],
        mutated.loc[target, factor_columns],
        check_names=False,
    )
    assert not original.loc[
        target + 1,
        ["momentum_return_short", "drawdown_from_peak"],
    ].equals(
        mutated.loc[
            target + 1,
            ["momentum_return_short", "drawdown_from_peak"],
        ]
    )


def test_factor_frame_has_common_warmup_and_bounded_volatility_sizing():
    factors = compute_approved_factor_frame(_bars())
    ready_indexes = factors.index[factors["all_factors_ready"]].tolist()

    assert ready_indexes[0] == COMMON_WARMUP_BARS - 1
    ready = factors.loc[factors["all_factors_ready"]]
    assert ready["volatility_size_multiplier"].between(0.5, 1.0).all()
    assert ready["drawdown_from_peak"].le(0.0).all()


def test_momentum_and_drawdown_states_follow_registered_direction():
    rising = _bars()
    rising["close"] = np.linspace(100.0, 220.0, len(rising))
    rising_factors = compute_approved_factor_frame(rising)
    assert rising_factors.iloc[-1]["momentum_direction"] == 1
    assert bool(rising_factors.iloc[-1]["drawdown_long_allowed"]) is True

    drawdown = rising.copy()
    drawdown.loc[260:, "close"] = np.linspace(
        210.0,
        130.0,
        len(drawdown) - 260,
    )
    drawdown_factors = compute_approved_factor_frame(drawdown)
    assert drawdown_factors.iloc[-1]["drawdown_from_peak"] < -0.20
    assert bool(
        drawdown_factors.iloc[-1]["drawdown_long_allowed"]
    ) is False


def test_candidate_policies_are_single_factor_and_share_warmup():
    row = {
        "all_factors_ready": True,
        "volatility_size_multiplier": 0.65,
        "momentum_direction": 1,
        "drawdown_long_allowed": False,
    }

    assert evaluate_candidate_policy(row, "baseline", "long").entry_allowed
    volatility = evaluate_candidate_policy(
        row,
        "volatility_state_sizing",
        "short",
    )
    assert volatility.entry_allowed
    assert volatility.position_size_multiplier == 0.65
    assert evaluate_candidate_policy(
        row,
        "momentum_persistence_confirmation",
        "long",
    ).entry_allowed
    assert not evaluate_candidate_policy(
        row,
        "momentum_persistence_confirmation",
        "short",
    ).entry_allowed
    assert not evaluate_candidate_policy(
        row,
        "drawdown_state_gate",
        "long",
    ).entry_allowed
    assert evaluate_candidate_policy(
        row,
        "drawdown_state_gate",
        "short",
    ).entry_allowed

    not_ready = {**row, "all_factors_ready": False}
    assert not evaluate_candidate_policy(
        not_ready,
        "baseline",
        "long",
    ).entry_allowed


def test_manifest_locks_source_code_family_and_statistical_budget(
    governed_source,
):
    manifest = prereg.build_preregistration_manifest()

    assert manifest["approved_card_ids"] == list(APPROVED_CARD_IDS)
    assert tuple(
        row["candidate_id"] for row in manifest["candidate_family"]
    ) == REGISTERED_CANDIDATE_IDS
    assert all(
        not row["interaction_terms"]
        for row in manifest["candidate_family"]
    )
    assert manifest["statistical_protocol"]["candidate_count"] == 4
    assert (
        manifest["statistical_protocol"]["non_control_hypothesis_count"]
        == 3
    )
    assert (
        manifest["statistical_protocol"]["multiplicity_method"]
        == "holm_bonferroni"
    )
    assert manifest["human_approval_recorded"] is True
    assert manifest["implementation_authorized"] is True
    assert manifest["backtest_authorized"] is False
    assert manifest["development_backtest_authorized"] is False
    assert manifest["holdout_access_authorized"] is False
    assert manifest["market_data_accessed"] is False
    assert manifest["statistical_budget_reserved"] is True
    assert manifest["statistical_budget_consumed"] is False
    assert len(manifest["implementation_source_sha256"]) == 64


def test_manifest_rejects_canonical_family_drift(governed_source):
    manifest = prereg.build_preregistration_manifest()
    drifted = deepcopy(manifest)
    drifted["candidate_family"][1]["policy_code"] = "tuned_after_results"
    payload = deepcopy(drifted)
    payload.pop("manifest_fingerprint")
    drifted["manifest_fingerprint"] = prereg._stable_hash(payload)

    with pytest.raises(ValueError, match="canonical approved family"):
        prereg.validate_preregistration_manifest(drifted)


def test_source_ledger_rejects_extra_result_fields(
    governed_source,
):
    batch, _, stage4, _ = governed_source
    _write_stage4_source(stage4, batch, {"test_sharpe": 3.0})

    with pytest.raises(ValueError, match="invalid keys"):
        prereg.build_preregistration_manifest()


def test_canonical_preregistration_ledger_replicates_without_new_budget(
    governed_source,
):
    _, _, _, ledger = governed_source
    manifest = prereg.build_preregistration_manifest()

    first = prereg.register_preregistration(manifest)
    second = prereg.register_preregistration(manifest)

    assert first["registration_type"] == "new"
    assert first["preregistration_budget_consumed"] is True
    assert second["registration_type"] == "replication"
    assert second["preregistration_budget_consumed"] is False
    assert first["statistical_budget_consumed"] is False
    assert first["backtest_authorized"] is False
    assert len(prereg.read_preregistration_ledger()) == 2
    assert ledger.exists()
    assert not inspect.signature(
        prereg.build_preregistration_manifest
    ).parameters
    assert list(
        inspect.signature(prereg.register_preregistration).parameters
    ) == ["manifest"]


def test_stage5_control_plane_does_not_import_or_execute_backtest():
    source = inspect.getsource(prereg)

    assert "run_single_backtest" not in source
    assert "run_research_pipeline" not in source
    assert "load_or_fetch_bars" not in source
    assert "market_data_accessed\": True" not in source


def test_preregistration_cli_has_no_data_or_ledger_override(
    governed_source,
    tmp_path,
):
    runner = CliRunner()
    output_dir = tmp_path / "registered"

    result = runner.invoke(
        app,
        [
            "preregister-backtrader-approved-factors",
            "--out",
            str(output_dir),
        ],
    )

    assert result.exit_code == 0, result.output
    assert "backtest_authorized=False" in result.output
    assert (output_dir / "factor_preregistration.json").exists()
    assert (output_dir / "implementation_specs.json").exists()
    assert (output_dir / "candidate_family.json").exists()
    assert (output_dir / "statistical_protocol.json").exists()
    assert (output_dir / "report.md").exists()

    alternate = runner.invoke(
        app,
        [
            "preregister-backtrader-approved-factors",
            "--ledger",
            str(tmp_path / "alternate.jsonl"),
        ],
    )
    data_input = runner.invoke(
        app,
        [
            "preregister-backtrader-approved-factors",
            "--input",
            str(tmp_path / "market.parquet"),
        ],
    )
    assert alternate.exit_code != 0
    assert data_input.exit_code != 0


def test_tracked_stage5_preregistration_replays_exactly(governed_source):
    root = Path(__file__).resolve().parents[2]
    tracked = json.loads(
        (
            root
            / "docs/research/tsla_stage5_factor_preregistration.json"
        ).read_text(encoding="utf-8")
    )

    prereg.validate_preregistration_manifest(tracked)
    rebuilt = prereg.build_preregistration_manifest()

    assert tracked == rebuilt
    assert tracked["preregistration_id"] == "0a11f56e9da51d3b9d740594"
    assert tracked["source_batch_id"] == "5704a63b9986105e9c302274"
    assert tracked["backtest_authorized"] is False
    assert tracked["market_data_accessed"] is False


def test_versioned_source_snapshots_support_clean_checkout_replay():
    root = Path(__file__).resolve().parents[2]

    assert discovery._STAGE3_RESEARCH_LEDGER == (
        root / "docs/research/tsla_stage3_factor_ledger_snapshot.jsonl"
    )
    assert prereg._SOURCE_HYPOTHESIS_LEDGER == (
        root / "docs/research/tsla_stage4_hypothesis_ledger_snapshot.jsonl"
    )
    assert discovery._STAGE3_RESEARCH_LEDGER.is_file()
    assert prereg._SOURCE_HYPOTHESIS_LEDGER.is_file()

    tracked = json.loads(
        (
            root
            / "docs/research/tsla_stage5_factor_preregistration.json"
        ).read_text(encoding="utf-8")
    )
    rebuilt = prereg.build_preregistration_manifest()

    assert rebuilt == tracked
    prereg.validate_preregistration_manifest(rebuilt)
