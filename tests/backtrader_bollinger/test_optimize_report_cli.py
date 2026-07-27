import pandas as pd
import pytest
import yaml
import json
from typer.testing import CliRunner

from chanback.cli import app
from chanback.backtrader_bollinger.optimize import (
    build_cost_sensitivity,
    choose_best_params,
    split_bars,
)
from chanback.backtrader_bollinger.report import (
    build_factor_markdown_report,
    build_markdown_report,
    write_factor_outputs,
    write_research_outputs,
)


def _multi_year_bars() -> pd.DataFrame:
    rows = []
    for i, ts in enumerate(pd.date_range("2015-01-02", "2024-03-31", freq="B", tz="UTC")):
        close = 100 + i * 0.03 + (i % 20) * 0.02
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


def test_split_bars_uses_fixed_train_validation_test_forward_dates():
    splits = split_bars(_multi_year_bars())

    assert splits["train"]["ts"].min().year == 2015
    assert splits["validation"]["ts"].min().year == 2020
    assert splits["test"]["ts"].min().year == 2022
    assert splits["forward"]["ts"].min().year == 2024


def _candidate(
    params_id: str,
    train_ir: float,
    validation_ir: float,
    train_alpha: float,
    validation_alpha: float,
    train_volatility_matched_excess: float = 0.05,
    validation_volatility_matched_excess: float = 0.06,
    validation_drawdown: float = -0.10,
    validation_trades: int = 8,
    validation_turnover: float = 2.0,
) -> dict:
    return {
        "params_id": params_id,
        "train_beta_adjusted_information_ratio": train_ir,
        "validation_beta_adjusted_information_ratio": validation_ir,
        "train_annualized_alpha": train_alpha,
        "validation_annualized_alpha": validation_alpha,
        "train_volatility_matched_excess_return": train_volatility_matched_excess,
        "validation_volatility_matched_excess_return": validation_volatility_matched_excess,
        "train_max_drawdown": -0.12,
        "validation_max_drawdown": validation_drawdown,
        "train_trade_count": 10,
        "validation_trade_count": validation_trades,
        "train_turnover": 2.5,
        "validation_turnover": validation_turnover,
    }


def test_choose_best_params_prefers_cross_fold_robustness():
    rows = [
        _candidate("validation_spike", -1.0, 4.0, -0.05, 0.30),
        _candidate("robust", 0.9, 1.1, 0.08, 0.10),
        _candidate("thin", 1.5, 1.6, 0.12, 0.14, validation_trades=1),
    ]

    best = choose_best_params(rows, constraints={"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20})

    assert best["params_id"] == "robust"
    assert best["passes_constraints"] is True
    assert best["pareto_front"] is True
    assert 0.0 <= best["selection_score"] <= 1.0


def test_choose_best_params_rejects_pool_when_no_candidate_passes():
    rows = [_candidate("failed", 1.0, 1.0, 0.1, 0.1, validation_drawdown=-0.80)]

    with pytest.raises(ValueError, match="no parameter results passed constraints"):
        choose_best_params(rows, constraints={"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20})


def test_cost_sensitivity_runs_frozen_params_across_configured_scenarios(monkeypatch):
    calls = []

    class FakeResult:
        metrics = {"total_return": 0.1, "beta_adjusted_information_ratio": 0.5}

    def fake_run_single_backtest(bars, params, initial_cash, commission, minimum_commission, slippage_bps):
        calls.append((len(bars), params["bb_period"], slippage_bps))
        return FakeResult()

    monkeypatch.setattr(
        "chanback.backtrader_bollinger.optimize.run_single_backtest",
        fake_run_single_backtest,
    )
    config = _small_config()
    config["costs"]["slippage_scenarios_bps"] = [0, 5, 10]
    from chanback.backtrader_bollinger.config import (
        BenchmarkConfig,
        BollingerConfig,
        CostConfig,
        DataConfig,
        OptimizationConfig,
        PortfolioConfig,
        ReportConfig,
        RiskConfig,
        StrategyConfig,
    )

    cfg = BollingerConfig(
        symbol="TSLA",
        data=DataConfig(**config["data"]),
        portfolio=PortfolioConfig(**config["portfolio"]),
        costs=CostConfig(**config["costs"]),
        strategy=StrategyConfig(**config["strategy"]),
        risk=RiskConfig(**config["risk"]),
        optimization=OptimizationConfig(**config["optimization"]),
        benchmarks=BenchmarkConfig(**config["benchmarks"]),
        report=ReportConfig(**config["report"]),
    )

    rows = build_cost_sensitivity(_multi_year_bars(), cfg, {"bb_period": 20})

    assert len(rows) == 12
    assert {row["split"] for row in rows} == {"train", "validation", "test", "forward"}
    assert {row["slippage_bps"] for row in rows} == {0, 5, 10}
    assert len(calls) == 12


def test_write_research_outputs_creates_required_files(tmp_path):
    payload = {
        "metadata": {"symbol": "TSLA", "data_source": "alpaca-cache", "target_timeframe": "1D", "costs_included": True},
        "data_quality": [{"segment": "all", "bar_count": 10}],
        "best_params": {"params_id": "p0000", "bb_period": 20},
        "optimization_results": [{"params_id": "p0000", "validation_sharpe": 1.0}],
        "sensitivity": [{"param": "bb_period", "value": 20, "validation_sharpe": 1.0}],
        "cost_sensitivity": [{"split": "test", "slippage_bps": 10, "total_return": 0.08}],
        "split_metrics": [{"split": "test", "sharpe": 0.5}],
        "segment_metrics": [{"segment": "2022-2023", "total_return": 0.1}],
        "benchmark_metrics": [{"name": "buy_hold", "total_return": 0.2}],
        "equity_curve": [{"ts": "2022-01-03T00:00:00+00:00", "equity": 100000}],
        "drawdown_curve": [{"ts": "2022-01-03T00:00:00+00:00", "drawdown": 0}],
        "trades": [],
        "signals": [],
    }

    write_research_outputs(payload, tmp_path)

    for name in (
        "metadata.json",
        "data_quality.csv",
        "best_params.json",
        "optimization_results.csv",
        "sensitivity.csv",
        "cost_sensitivity.csv",
        "split_metrics.csv",
        "segment_metrics.csv",
        "benchmark_metrics.csv",
        "equity_curve.csv",
        "drawdown_curve.csv",
        "trades.csv",
        "signals.csv",
        "report.md",
    ):
        assert (tmp_path / name).exists()


def test_markdown_report_flags_mixed_forward_performance():
    report = build_markdown_report(
        {
            "metadata": {"symbol": "TSLA", "target_timeframe": "1D"},
            "best_params": {"params_id": "p0000"},
            "split_metrics": [
                {
                    "split": "test",
                    "beta_adjusted_information_ratio": 0.8,
                    "annualized_alpha": 0.12,
                    "volatility_matched_excess_return": 0.04,
                },
                {
                    "split": "forward",
                    "beta_adjusted_information_ratio": 0.47,
                    "annualized_alpha": -0.03,
                    "volatility_matched_excess_return": -0.02,
                },
            ],
            "benchmark_metrics": [],
        }
    )

    assert "mixed out-of-sample" in report
    assert "forward" in report
    assert "improved out-of-sample" not in report


def test_markdown_report_does_not_claim_alpha_when_volatility_matched_excess_is_negative():
    report = build_markdown_report(
        {
            "metadata": {"symbol": "TSLA", "target_timeframe": "1D"},
            "best_params": {"params_id": "p0000"},
            "split_metrics": [
                {
                    "split": "test",
                    "beta_adjusted_information_ratio": 0.8,
                    "annualized_alpha": 0.12,
                    "volatility_matched_excess_return": -0.01,
                },
                {
                    "split": "forward",
                    "beta_adjusted_information_ratio": 0.5,
                    "annualized_alpha": 0.05,
                    "volatility_matched_excess_return": -0.02,
                },
            ],
            "benchmark_metrics": [],
        }
    )

    assert "did not prove" in report
    assert "produced positive" not in report


def test_factor_report_records_no_promotion_and_historical_holdout_warning(tmp_path):
    payload = {
        "metadata": {"symbol": "TSLA", "target_timeframe": "1D"},
        "factor_library": [{"profile_id": "baseline", "overrides": {}}],
        "best_factor_profile": {
            "rank_winner": "baseline",
            "selected_profile": "baseline",
            "promoted": False,
            "promotion_reasons": ["baseline won the development-only ranking"],
        },
        "selected_split_metrics": [{"split": "test", "total_return": 0.1}],
        "baseline_split_metrics": [{"split": "test", "total_return": 0.1}],
        "incremental_split_metrics": [{"split": "test", "delta_total_return": 0.0}],
    }

    write_factor_outputs(payload, tmp_path)
    report = build_factor_markdown_report(payload)

    assert "No structural factor was promoted" in report
    assert "not a fresh lockbox" in report
    assert (tmp_path / "factor_library.json").exists()
    assert (tmp_path / "best_factor_profile.json").exists()
    assert (tmp_path / "factor_development_results.csv").exists()
    assert (tmp_path / "report.md").exists()


def test_cli_runs_from_cached_alpaca_file(tmp_path):
    src = tmp_path / "alpaca_tsla.parquet"
    out = tmp_path / "out"
    cfg = tmp_path / "cfg.yml"
    _multi_year_bars().to_parquet(src)
    cfg.write_text(yaml.safe_dump(_small_config()), encoding="utf-8")

    res = CliRunner().invoke(
        app,
        [
            "run-backtrader-bollinger",
            "--input",
            str(src),
            "--symbol",
            "TSLA",
            "--out",
            str(out),
            "--config",
            str(cfg),
        ],
    )

    assert res.exit_code == 0, res.output
    assert (out / "metadata.json").exists()
    assert (out / "best_params.json").exists()
    assert (out / "report.md").exists()
    metadata = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["slippage_bps"] == 0
    assert metadata["slippage_scenarios_bps"] == [2, 5, 10]
    assert metadata["selection_splits"] == ["train", "validation"]
    assert metadata["holdout_splits"] == ["test", "forward"]
    assert metadata["benchmark_ablation_base"] == "selected_params"
    assert metadata["allow_short"] is True
    assert "volume_winsorize_quantile" in metadata
    assert metadata["stop_loss_atr"] == 2.0


def test_factor_cli_runs_from_cached_alpaca_file(tmp_path):
    src = tmp_path / "alpaca_tsla.parquet"
    out = tmp_path / "factor-out"
    cfg = tmp_path / "cfg.yml"
    ledger = tmp_path / "experiment-ledger.jsonl"
    _multi_year_bars().to_parquet(src)
    cfg.write_text(yaml.safe_dump(_small_config()), encoding="utf-8")

    res = CliRunner().invoke(
        app,
        [
            "run-backtrader-bollinger-factors",
            "--input",
            str(src),
            "--symbol",
            "TSLA",
            "--out",
            str(out),
            "--config",
            str(cfg),
            "--ledger",
            str(ledger),
        ],
    )

    assert res.exit_code == 0, res.output
    profile = json.loads((out / "best_factor_profile.json").read_text(encoding="utf-8"))
    metadata = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert profile["selected_profile"] in {
        "baseline",
        "long_only",
        "short_trend_gate",
        "directional_trend_gate",
        "volume_off",
        "volume_zscore_0",
        "volume_zscore_05",
    }
    assert metadata["experiment_type"] == "governed_factor_whitelist"
    assert metadata["llm_used"] is False
    assert (out / "experiment_manifest.json").exists()
    assert (out / "search_budget.json").exists()
    assert (out / "multiplicity_results.csv").exists()
    assert (out / "ledger_event.json").exists()
    assert (out / "incremental_split_metrics.csv").exists()
    assert (out / "report.md").exists()
    assert len(ledger.read_text(encoding="utf-8").splitlines()) == 2


def _small_config() -> dict:
    return {
        "symbol": "TSLA",
        "data": {
            "provider": "alpaca",
            "input_timeframe": "1D",
            "target_timeframe": "1D",
            "rth_only": True,
            "adjustment": "split",
            "extended_hours": False,
        },
        "portfolio": {"initial_cash": 100000, "risk_per_trade": 0.01, "max_position_pct": 0.95, "min_trade_shares": 1},
        "costs": {"commission_per_share": 0.0, "minimum_commission": 0.0, "slippage_bps": 0},
        "strategy": {"allow_short": True, "breakout_buffer_bps": 0, "volume_winsorize_quantile": None},
        "risk": {"max_holding_days": 30, "atr_period": 14, "stop_loss_atr": 2.0, "trailing_atr": 3.0, "take_profit_atr": None},
        "optimization": {
            "grid": {
                "bb_period": [20],
                "bb_devfactor": [1.5],
                "bandwidth_lookback": [30],
                "bandwidth_quantile": [0.25],
                "volume_sma_period": [20],
                "volume_multiplier": [1.0],
            },
            "constraints": {"max_drawdown": -0.80, "min_trades": 0, "max_turnover": 100},
            "objective": "validation_risk_adjusted_excess",
        },
        "factor_experiments": {
            "enabled": True,
            "base_params": {
                "bb_period": 20,
                "bb_devfactor": 2.0,
                "bandwidth_lookback": 90,
                "bandwidth_quantile": 0.15,
                "volume_sma_period": 20,
                "volume_multiplier": 1.2,
            },
            "profiles": [
                "baseline",
                "long_only",
                "short_trend_gate",
                "directional_trend_gate",
                "volume_off",
                "volume_zscore_0",
                "volume_zscore_05",
            ],
        },
        "benchmarks": {
            "run_buy_hold": True,
            "run_no_volume": True,
            "run_no_bandwidth": True,
            "run_long_only": True,
            "run_donchian": True,
            "donchian_period": 55,
        },
        "report": {"max_signal_rows": 200},
    }
