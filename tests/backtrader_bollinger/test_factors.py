from dataclasses import replace

import pandas as pd
import pytest

from chanback.backtrader_bollinger.config import load_bollinger_config
from chanback.backtrader_bollinger.factor_experiment import (
    apply_promotion_gate,
    run_factor_experiment,
)
from chanback.backtrader_bollinger.factors import (
    resolve_factor_profiles,
    validate_base_params,
)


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


def _metrics(beta_ir: float, alpha: float, volatility_matched: float) -> dict:
    return {
        "total_return": 0.10,
        "annual_return": 0.05,
        "sharpe": 0.8,
        "max_drawdown": -0.10,
        "beta": 0.2,
        "annualized_alpha": alpha,
        "beta_adjusted_information_ratio": beta_ir,
        "volatility_matched_excess_return": volatility_matched,
        "trade_count": 10,
        "turnover": 1.0,
    }


def test_default_factor_config_freezes_stage_one_params():
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")

    assert config.factor_experiments.enabled is True
    assert config.factor_experiments.base_params["bb_period"] == 20
    assert config.factor_experiments.base_params["bandwidth_lookback"] == 90
    assert config.factor_experiments.profiles[0] == "baseline"


def test_factor_registry_rejects_unknown_profile():
    with pytest.raises(ValueError, match="unknown factor profiles"):
        resolve_factor_profiles(("baseline", "llm_generated_formula"))


def test_frozen_base_params_reject_arbitrary_fields():
    with pytest.raises(ValueError, match="unsupported=custom_formula"):
        validate_base_params(
            {
                "bb_period": 20,
                "bb_devfactor": 2.0,
                "bandwidth_lookback": 90,
                "bandwidth_quantile": 0.15,
                "volume_sma_period": 20,
                "volume_multiplier": 1.2,
                "custom_formula": "close / future_close",
            }
        )


def test_frozen_base_params_reject_valid_but_non_p0052_values():
    with pytest.raises(ValueError, match="exactly match frozen stage-one p0052"):
        validate_base_params(
            {
                "bb_period": 30,
                "bb_devfactor": 2.2,
                "bandwidth_lookback": 120,
                "bandwidth_quantile": 0.1,
                "volume_sma_period": 20,
                "volume_multiplier": 1.5,
            }
        )


def test_promotion_gate_keeps_baseline_when_rank_winner_loses_a_robustness_gate():
    baseline = {
        "profile_id": "baseline",
        "selection_score": 0.6,
        "median_development_beta_adjusted_information_ratio": 0.5,
        "worst_development_beta_adjusted_information_ratio": 0.4,
        "worst_development_annualized_alpha": 0.03,
        "worst_development_volatility_matched_excess_return": 0.01,
    }
    candidate = {
        **baseline,
        "profile_id": "volume_off",
        "selection_score": 0.8,
        "median_development_beta_adjusted_information_ratio": 0.7,
        "worst_development_beta_adjusted_information_ratio": 0.6,
        "worst_development_annualized_alpha": 0.05,
        "worst_development_volatility_matched_excess_return": -0.02,
    }

    selected, promoted, reasons = apply_promotion_gate(candidate, baseline)

    assert selected["profile_id"] == "baseline"
    assert promoted is False
    assert any("volatility_matched" in reason for reason in reasons)


def test_factor_experiment_promotes_only_from_development_metrics(monkeypatch):
    calls = []

    class FakeResult:
        def __init__(self, metrics):
            self.metrics = metrics

    def fake_run(bars, params, initial_cash, commission, minimum_commission, slippage_bps):
        calls.append(
            {
                "start_year": pd.to_datetime(bars["ts"], utc=True).min().year,
                "end_year": pd.to_datetime(bars["ts"], utc=True).max().year,
                "allow_short": params["allow_short"],
                "slippage_bps": slippage_bps,
            }
        )
        if params["allow_short"]:
            return FakeResult(_metrics(0.5, 0.04, 0.01))
        return FakeResult(_metrics(0.9, 0.08, 0.03))

    monkeypatch.setattr(
        "chanback.backtrader_bollinger.factor_experiment.run_single_backtest",
        fake_run,
    )
    monkeypatch.setattr(
        "chanback.backtrader_bollinger.optimize.run_single_backtest",
        fake_run,
    )
    config = load_bollinger_config("configs/tsla_backtrader_bollinger.yml")
    config = replace(
        config,
        factor_experiments=replace(
            config.factor_experiments,
            profiles=("baseline", "long_only"),
        ),
        optimization=replace(
            config.optimization,
            constraints={"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20},
        ),
    )

    result = run_factor_experiment(_multi_year_bars(), config)

    assert result["best_factor_profile"]["selected_profile"] == "long_only"
    assert result["best_factor_profile"]["promoted"] is True
    assert result["best_factor_profile"]["effective_factor_controls"]["allow_short"] is False
    development = result["development_results"]
    assert set(development["profile_id"]) == {"baseline", "long_only"}
    assert not any(column.startswith("test_") or column.startswith("forward_") for column in development)
    assert set(result["selected_split_metrics"]["split"]) == {
        "train",
        "validation",
        "test",
        "forward",
    }
    assert calls[0]["end_year"] == 2019
    assert calls[1]["start_year"] == 2020
