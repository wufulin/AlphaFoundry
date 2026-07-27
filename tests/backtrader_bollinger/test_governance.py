import pandas as pd
import pytest

from chanback.backtrader_bollinger.config import load_bollinger_config
from chanback.backtrader_bollinger.factors import FactorProfile, resolve_factor_profiles
from chanback.backtrader_bollinger.governance import (
    build_experiment_manifest,
    complete_experiment,
    holm_adjusted_p_values,
    paired_moving_block_bootstrap,
    read_experiment_ledger,
    register_experiment,
    validate_search_budget,
)
from chanback.backtrader_bollinger.governed_experiment import apply_governed_promotion_gate


def _multi_year_bars() -> pd.DataFrame:
    rows = []
    for i, ts in enumerate(pd.date_range("2015-01-02", "2024-03-31", freq="B", tz="UTC")):
        close = 100 + i * 0.03
        rows.append(
            {
                "symbol": "TSLA",
                "ts": ts,
                "open": close,
                "high": close + 1,
                "low": close - 1,
                "close": close,
                "volume": 10000 + (i % 5) * 1000,
            }
        )
    return pd.DataFrame(rows)


def test_default_whitelist_exhausts_registered_search_budget():
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    profiles = resolve_factor_profiles(config.factor_experiments.profiles)

    budget = validate_search_budget(profiles)

    assert budget["candidate_count"] == 7
    assert budget["non_control_hypothesis_count"] == 5
    assert budget["variants_by_hypothesis"]["volume_surprise"] == 2
    assert budget["budget_exhausted"] is True


def test_search_budget_rejects_duplicate_behavior():
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    profiles = resolve_factor_profiles(config.factor_experiments.profiles)
    original = next(
        profile for profile in profiles if profile.profile_id == "volume_zscore_0"
    )
    duplicate = FactorProfile(
        profile_id="volume_zscore_05",
        dimension=original.dimension,
        hypothesis=original.hypothesis,
        falsification=original.falsification,
        overrides=original.overrides,
    )
    modified = [
        duplicate if profile.profile_id == duplicate.profile_id else profile
        for profile in profiles
    ]

    with pytest.raises(ValueError, match="duplicate factor behavior"):
        validate_search_budget(modified)


def test_search_budget_rejects_candidate_family_subset():
    profiles = resolve_factor_profiles(("baseline", "long_only"))

    with pytest.raises(ValueError, match="must exactly match"):
        validate_search_budget(profiles)


def test_paired_block_bootstrap_is_deterministic_for_positive_increment():
    index = pd.date_range("2020-01-01", periods=240, freq="B", tz="UTC")
    baseline = pd.Series(0.0, index=index)
    candidate = pd.Series(0.001, index=index)

    first = paired_moving_block_bootstrap(candidate, baseline, 400, 20, 7)
    second = paired_moving_block_bootstrap(candidate, baseline, 400, 20, 7)

    assert first == second
    assert first.raw_p_value < 0.01
    assert first.observed_mean_daily_increment == pytest.approx(0.001)


def test_holm_adjustment_controls_familywise_error():
    adjusted = holm_adjusted_p_values({"a": 0.01, "b": 0.04, "c": 0.03})

    assert adjusted == pytest.approx({"a": 0.03, "c": 0.06, "b": 0.06})


def test_manifest_ignores_holdout_value_changes_for_experiment_identity():
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    bars = _multi_year_bars()
    changed = bars.copy()
    changed.loc[pd.to_datetime(changed["ts"], utc=True).dt.year >= 2022, "close"] *= 1.5

    original = build_experiment_manifest(bars, config)
    holdout_changed = build_experiment_manifest(changed, config)

    assert original["development_data_fingerprint"] == holdout_changed[
        "development_data_fingerprint"
    ]
    assert original["experiment_id"] == holdout_changed["experiment_id"]


def test_manifest_identity_is_stable_when_input_rows_are_reordered():
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    bars = _multi_year_bars()
    reordered = bars.sample(frac=1.0, random_state=7).reset_index(drop=True)

    original = build_experiment_manifest(bars, config)
    shuffled = build_experiment_manifest(reordered, config)

    assert original["development_data_fingerprint"] == shuffled[
        "development_data_fingerprint"
    ]
    assert original["experiment_id"] == shuffled["experiment_id"]


def test_append_only_ledger_marks_replication_and_rejects_protocol_drift(tmp_path):
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    manifest = build_experiment_manifest(_multi_year_bars(), config)
    ledger = tmp_path / "experiments.jsonl"

    first = register_experiment(ledger, manifest)
    second = register_experiment(ledger, manifest)

    assert first["registration_type"] == "new"
    assert first["budget_consumed"] is True
    assert second["registration_type"] == "replication"
    assert second["budget_consumed"] is False
    assert first["protocol_fingerprint"] == manifest["protocol_fingerprint"]
    assert len(first["protocol_fingerprint"]) == 64

    conflicting = {
        **manifest,
        "experiment_id": "different-experiment",
        "candidate_set_fingerprint": "different-candidates",
    }
    with pytest.raises(ValueError, match="family is already locked"):
        register_experiment(ledger, conflicting)

    tampered_protocol = {
        **manifest,
        "protocol_fingerprint": "tampered",
    }
    with pytest.raises(ValueError, match="does not match the registered manifest"):
        register_experiment(ledger, tampered_protocol)

    completion = complete_experiment(
        ledger,
        manifest,
        {
            "rank_winner": "baseline",
            "selected_profile": "baseline",
            "promoted": False,
            "multiplicity": {},
        },
    )
    assert completion["holdout_metrics_redacted"] is True
    assert "total_return" not in completion
    assert [event["event_type"] for event in read_experiment_ledger(ledger)] == [
        "registered",
        "registered",
        "completed",
    ]


def test_governed_gate_reverts_rank_winner_that_fails_holm():
    baseline = {
        "profile_id": "baseline",
        "selection_score": 0.5,
        "median_development_beta_adjusted_information_ratio": 0.4,
        "worst_development_beta_adjusted_information_ratio": 0.3,
        "worst_development_annualized_alpha": 0.02,
        "worst_development_volatility_matched_excess_return": -0.03,
    }
    winner = {
        **baseline,
        "profile_id": "volume_zscore_05",
        "selection_score": 0.8,
        "median_development_beta_adjusted_information_ratio": 0.7,
        "worst_development_beta_adjusted_information_ratio": 0.5,
        "worst_development_annualized_alpha": 0.04,
        "worst_development_volatility_matched_excess_return": -0.01,
    }

    selected, promoted, reasons = apply_governed_promotion_gate(
        winner,
        baseline,
        {"holm_adjusted_p_value": 0.4, "reject_incremental_null": False},
    )

    assert selected["profile_id"] == "baseline"
    assert promoted is False
    assert "Holm" in reasons[0]


def test_governed_gate_promotes_winner_that_passes_holm():
    baseline = {
        "profile_id": "baseline",
        "selection_score": 0.5,
        "median_development_beta_adjusted_information_ratio": 0.4,
        "worst_development_beta_adjusted_information_ratio": 0.3,
        "worst_development_annualized_alpha": 0.02,
        "worst_development_volatility_matched_excess_return": -0.03,
    }
    winner = {
        **baseline,
        "profile_id": "volume_zscore_05",
        "selection_score": 0.8,
        "median_development_beta_adjusted_information_ratio": 0.7,
        "worst_development_beta_adjusted_information_ratio": 0.5,
        "worst_development_annualized_alpha": 0.04,
        "worst_development_volatility_matched_excess_return": -0.01,
    }

    selected, promoted, reasons = apply_governed_promotion_gate(
        winner,
        baseline,
        {"holm_adjusted_p_value": 0.05, "reject_incremental_null": True},
    )

    assert selected["profile_id"] == "volume_zscore_05"
    assert promoted is True
    assert "passed" in reasons[0]
