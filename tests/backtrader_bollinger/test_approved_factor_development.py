from __future__ import annotations

import json
import re
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from typer.testing import CliRunner

from chanback.backtrader_bollinger.approved_factor_development import (
    DEVELOPMENT_END,
    EXPECTED_PREREGISTRATION_ID,
    _validated_source,
    build_development_manifest,
    complete_development_experiment,
    invalidate_development_experiment,
    read_development_parquet,
    register_development_experiment,
    run_development_experiment,
    validate_development_manifest,
    write_development_outputs,
)
from chanback.backtrader_bollinger.approved_factor_strategy import (
    run_approved_factor_backtest,
)
from chanback.backtrader_bollinger.approved_factors import (
    REGISTERED_CANDIDATE_IDS,
    compute_approved_factor_frame,
)
from chanback.backtrader_bollinger.config import load_bollinger_config
from chanback.backtrader_bollinger.runner import BacktraderRunResult
from chanback.cli import app


runner = CliRunner()
PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "configs" / "tsla_backtrader_bollinger.yml"
EXPECTED_DEVELOPMENT_FINGERPRINT = (
    "2482eded4a8046ae2805d926a8091c0fa93f05abc9d1f522ca57424f0a52dd3b"
)


def _development_bars() -> pd.DataFrame:
    timestamps = pd.bdate_range(
        "2016-01-04",
        "2021-12-31",
        tz="UTC",
    )
    phase = np.linspace(0, 30 * np.pi, len(timestamps))
    close = 40.0 + np.linspace(0, 160, len(timestamps)) + np.sin(phase) * 8
    return pd.DataFrame(
        {
            "symbol": "TSLA",
            "ts": timestamps,
            "open": close * 0.995,
            "high": close * 1.015,
            "low": close * 0.985,
            "close": close,
            "volume": 1_000_000 + np.arange(len(timestamps)) * 100,
        }
    )


def _manifest(monkeypatch) -> tuple[dict, object, pd.DataFrame]:
    from chanback.backtrader_bollinger import approved_factor_development as module

    bars = _development_bars()
    config = load_bollinger_config(CONFIG_PATH)
    monkeypatch.setattr(
        module,
        "_development_data_fingerprint",
        lambda _: EXPECTED_DEVELOPMENT_FINGERPRINT,
    )
    return build_development_manifest(bars, config), config, bars


def test_source_preregistration_snapshot_is_self_contained():
    manifest, event, batch = _validated_source()

    assert manifest["preregistration_id"] == EXPECTED_PREREGISTRATION_ID
    assert event["registration_type"] == "new"
    assert event["statistical_budget_consumed"] is False
    assert batch["context_snapshot"]["source_research"][
        "development_data_fingerprint"
    ] == EXPECTED_DEVELOPMENT_FINGERPRINT


def test_read_development_parquet_accepts_only_development_rows(tmp_path):
    path = tmp_path / "TSLA_1d_development.parquet"
    _development_bars().to_parquet(path, index=False)

    bars, metadata = read_development_parquet(path)

    assert bars["ts"].max() < DEVELOPMENT_END
    assert set(metadata) >= {
        "row_group_ranges",
        "holdout_rows_loaded",
        "bar_count",
    }
    assert metadata["holdout_rows_loaded"] == 0
    assert metadata["bar_count"] == len(bars)


def test_read_development_parquet_rejects_holdout_before_loading(
    tmp_path,
    monkeypatch,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    path = tmp_path / "mixed.parquet"
    mixed = pd.concat(
        [
            _development_bars(),
            pd.DataFrame(
                {
                    "symbol": ["TSLA"],
                    "ts": [pd.Timestamp("2022-01-03", tz="UTC")],
                    "open": [350.0],
                    "high": [355.0],
                    "low": [345.0],
                    "close": [352.0],
                    "volume": [2_000_000.0],
                }
            ),
        ],
        ignore_index=True,
    )
    mixed.to_parquet(path, index=False)
    monkeypatch.setattr(
        module.pd,
        "read_parquet",
        lambda *args, **kwargs: pytest.fail(
            "holdout-bearing parquet was loaded"
        ),
    )

    with pytest.raises(ValueError, match="outside 2015-01-01"):
        read_development_parquet(path)


def test_read_development_parquet_rejects_mixed_symbols_before_loading(
    tmp_path,
    monkeypatch,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    path = tmp_path / "mixed-symbols.parquet"
    mixed = _development_bars()
    mixed.loc[len(mixed)] = {
        "symbol": "AAPL",
        "ts": pd.Timestamp("2021-12-31 06:00:00", tz="UTC"),
        "open": 175.0,
        "high": 177.0,
        "low": 174.0,
        "close": 176.0,
        "volume": 2_000_000.0,
    }
    mixed.to_parquet(path, index=False)
    monkeypatch.setattr(
        module.pd,
        "read_parquet",
        lambda *args, **kwargs: pytest.fail(
            "mixed-symbol parquet was loaded"
        ),
    )

    with pytest.raises(ValueError, match="only TSLA"):
        read_development_parquet(path)


def test_read_development_parquet_rejects_unknown_symbol_null_count(
    tmp_path,
    monkeypatch,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    path = tmp_path / "unknown-null-count.parquet"
    path.touch()
    ts_statistics = SimpleNamespace(
        has_min_max=True,
        min=pd.Timestamp("2016-01-04", tz="UTC"),
        max=pd.Timestamp("2021-12-31", tz="UTC"),
    )
    symbol_statistics = SimpleNamespace(
        has_min_max=True,
        min="TSLA",
        max="TSLA",
        has_null_count=False,
        null_count=None,
    )
    columns = [
        "symbol",
        "ts",
        "open",
        "high",
        "low",
        "close",
        "volume",
    ]
    row_group = SimpleNamespace(
        num_rows=1,
        column=lambda index: SimpleNamespace(
            statistics=(
                symbol_statistics if index == 0 else ts_statistics
            )
        ),
    )
    parquet = SimpleNamespace(
        schema_arrow=SimpleNamespace(names=columns),
        metadata=SimpleNamespace(
            num_row_groups=1,
            row_group=lambda index: row_group,
        ),
    )
    monkeypatch.setattr(module.pq, "ParquetFile", lambda _: parquet)
    monkeypatch.setattr(
        module.pd,
        "read_parquet",
        lambda *args, **kwargs: pytest.fail(
            "parquet with unknown symbol null count was loaded"
        ),
    )

    with pytest.raises(ValueError, match="only TSLA"):
        read_development_parquet(path)


def test_execution_fingerprint_covers_inherited_strategy_and_dependencies():
    from chanback.backtrader_bollinger import approved_factor_development as module

    paths = set(module._EXECUTION_SOURCE_RELATIVE_PATHS)
    required = {
        "pyproject.toml",
        "uv.lock",
        "src/chanback/backtrader_bollinger/approved_factor_development.py",
        "src/chanback/backtrader_bollinger/approved_factor_strategy.py",
        "src/chanback/backtrader_bollinger/approved_factors.py",
        "src/chanback/backtrader_bollinger/strategy.py",
        "src/chanback/backtrader_bollinger/metrics.py",
        "src/chanback/backtrader_bollinger/optimize.py",
        "src/chanback/backtrader_bollinger/governance.py",
    }

    assert required <= paths
    assert "src/chanback/backtrader_bollinger/runner.py" not in paths
    assert len(module._execution_source_sha256()) == 64


def test_manifest_locks_exact_family_and_development_boundary(monkeypatch):
    manifest, config, bars = _manifest(monkeypatch)

    assert [row["candidate_id"] for row in manifest["candidate_family"]] == list(
        REGISTERED_CANDIDATE_IDS
    )
    assert manifest["statistical_protocol"]["candidate_count"] == 4
    assert (
        manifest["statistical_protocol"]["interaction_candidates_allowed"]
        is False
    )
    assert manifest["execution_boundary"]["selection_splits"] == [
        "train",
        "validation",
    ]
    assert manifest["execution_boundary"]["holdout_rows_loaded"] == 0
    assert manifest["holdout_access_authorized"] is False
    assert manifest["holdout_accessed"] is False

    persisted = json.loads(json.dumps(manifest))
    validate_development_manifest(
        persisted,
        bars,
        config,
    )


def test_strategy_validation_history_does_not_emit_prestart_equity():
    bars = _development_bars()
    factors = compute_approved_factor_frame(bars)
    config = load_bollinger_config(CONFIG_PATH)
    params = {
        **config.factor_experiments.base_params,
        "allow_short": config.strategy.allow_short,
        "breakout_buffer_bps": config.strategy.breakout_buffer_bps,
        "volume_winsorize_quantile": (
            config.strategy.volume_winsorize_quantile
        ),
        "volume_confirmation": config.strategy.volume_confirmation,
        "volume_zscore_threshold": config.strategy.volume_zscore_threshold,
        "trend_filter": config.strategy.trend_filter,
        "trend_period": config.strategy.trend_period,
        "trend_slope_lookback": config.strategy.trend_slope_lookback,
        "max_holding_days": config.risk.max_holding_days,
        "atr_period": config.risk.atr_period,
        "stop_loss_atr": config.risk.stop_loss_atr,
        "trailing_atr": config.risk.trailing_atr,
        "take_profit_atr": config.risk.take_profit_atr,
        "risk_per_trade": config.portfolio.risk_per_trade,
        "max_position_pct": config.portfolio.max_position_pct,
        "min_trade_shares": config.portfolio.min_trade_shares,
    }

    result = run_approved_factor_backtest(
        bars,
        factors,
        "baseline",
        "2020-01-01",
        params,
        config.portfolio.initial_cash,
        config.costs.commission_per_share,
        config.costs.minimum_commission,
        config.costs.slippage_bps,
    )

    assert not result.equity_curve.empty
    assert pd.to_datetime(result.equity_curve["ts"]).min() >= pd.Timestamp(
        "2020-01-01"
    )
    assert all(
        pd.Timestamp(row["ts"]) >= pd.Timestamp("2020-01-01")
        for row in result.signals
    )
    assert all(
        pd.Timestamp(row["entry_ts"]) >= pd.Timestamp("2020-01-01")
        for row in result.trades
    )

    train_result = run_approved_factor_backtest(
        bars.loc[bars["ts"] < pd.Timestamp("2020-01-01", tz="UTC")],
        factors.loc[factors["ts"] < pd.Timestamp("2020-01-01", tz="UTC")],
        "baseline",
        "2015-01-01",
        params,
        config.portfolio.initial_cash,
        config.costs.commission_per_share,
        config.costs.minimum_commission,
        config.costs.slippage_bps,
    )
    first_ready = pd.Timestamp(
        factors.loc[factors["all_factors_ready"], "ts"].iloc[0]
    ).tz_localize(None)
    assert pd.to_datetime(
        train_result.equity_curve["ts"]
    ).min() == first_ready


def test_experiment_runs_exactly_four_candidates_across_two_splits(
    monkeypatch,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    manifest, config, bars = _manifest(monkeypatch)
    calls = []

    def fake_backtest(
        history_bars,
        factor_frame,
        candidate_id,
        trade_start,
        params,
        initial_cash,
        commission_per_share,
        minimum_commission,
        slippage_bps,
    ):
        calls.append(
            {
                "candidate_id": candidate_id,
                "trade_start": trade_start,
                "history_end": pd.to_datetime(
                    history_bars["ts"], utc=True
                ).max(),
                "factor_end": pd.to_datetime(
                    factor_frame["ts"], utc=True
                ).max(),
            }
        )
        level = {
            "baseline": 0.50,
            "volatility_state_sizing": 1.00,
            "momentum_persistence_confirmation": 0.20,
            "drawdown_state_gate": 0.30,
        }[candidate_id]
        metrics = {
            "total_return": level / 10,
            "annualized_return": level / 10,
            "sharpe": level,
            "max_drawdown": -0.10,
            "trade_count": 5,
            "turnover": 1.0,
            "annualized_alpha": level,
            "beta_adjusted_information_ratio": level,
            "volatility_matched_excess_return": level,
        }
        equity_start = pd.Timestamp(trade_start, tz="UTC")
        equity = pd.DataFrame(
            {
                "ts": [equity_start, equity_start + pd.Timedelta(days=1)],
                "equity": [initial_cash, initial_cash * (1 + level / 100)],
            }
        )
        return BacktraderRunResult([], [], equity, metrics)

    monkeypatch.setattr(
        module,
        "run_approved_factor_backtest",
        fake_backtest,
    )
    monkeypatch.setattr(
        module,
        "_evaluate_registered_multiplicity",
        lambda manifest, returns: pd.DataFrame(
            [
                {
                    "candidate_id": candidate_id,
                    "hypothesis_id": candidate_id,
                    "behavior_fingerprint": candidate_id,
                    "raw_p_value": 0.01 if "volatility" in candidate_id else 0.5,
                    "holm_adjusted_p_value": (
                        0.03 if "volatility" in candidate_id else 1.0
                    ),
                    "familywise_alpha": 0.10,
                    "reject_incremental_null": (
                        "volatility" in candidate_id
                    ),
                    "observed_mean_daily_increment": 0.001,
                    "observation_count": 100,
                }
                for candidate_id in REGISTERED_CANDIDATE_IDS
                if candidate_id != "baseline"
            ]
        ),
    )

    payload = run_development_experiment(bars, config, manifest)

    assert len(calls) == 8
    assert {(row["candidate_id"], row["trade_start"]) for row in calls} == {
        (candidate_id, start)
        for candidate_id in REGISTERED_CANDIDATE_IDS
        for start in ("2015-01-01", "2020-01-01")
    }
    assert all(row["history_end"] < DEVELOPMENT_END for row in calls)
    assert all(row["factor_end"] < DEVELOPMENT_END for row in calls)
    train_calls = [
        row for row in calls if row["trade_start"] == "2015-01-01"
    ]
    assert all(
        row["history_end"] < pd.Timestamp("2020-01-01", tz="UTC")
        for row in train_calls
    )
    assert payload["selected_candidate"]["rank_winner"] == (
        "volatility_state_sizing"
    )
    assert payload["selected_candidate"]["selected_candidate"] == (
        "volatility_state_sizing"
    )
    assert payload["selected_candidate"]["promoted"] is True
    assert set(payload["split_metrics"]["split"]) == {
        "train",
        "validation",
    }


def test_ledger_consumes_budget_once_and_never_marks_holdout(
    monkeypatch,
    tmp_path,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    manifest, _, _ = _manifest(monkeypatch)
    monkeypatch.setattr(
        module,
        "_DEVELOPMENT_LEDGER",
        tmp_path / "development.jsonl",
    )

    first = register_development_experiment(manifest)
    second = register_development_experiment(manifest)
    selected = {
        "rank_winner": "baseline",
        "selected_candidate": "baseline",
        "promoted": False,
        "multiplicity": {
            "holm_adjusted_p_value": 1.0,
            "reject_incremental_null": False,
        },
    }
    completion = complete_development_experiment(manifest, selected)
    events = [
        json.loads(line)
        for line in (tmp_path / "development.jsonl").read_text().splitlines()
    ]

    assert first["registration_type"] == "new"
    assert first["statistical_budget_consumed"] is True
    assert second["registration_type"] == "replication"
    assert second["statistical_budget_consumed"] is False
    assert completion["holdout_accessed"] is False
    assert all(event["holdout_accessed"] is False for event in events)


def test_invalidated_engineering_run_allows_one_budget_neutral_correction(
    monkeypatch,
    tmp_path,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    manifest, _, _ = _manifest(monkeypatch)
    monkeypatch.setattr(
        module,
        "_DEVELOPMENT_LEDGER",
        tmp_path / "correction.jsonl",
    )
    first = register_development_experiment(manifest)
    selected = {
        "rank_winner": "baseline",
        "selected_candidate": "baseline",
        "promoted": False,
        "multiplicity": {
            "holm_adjusted_p_value": 1.0,
            "reject_incremental_null": False,
        },
    }
    complete_development_experiment(manifest, selected)
    invalidated = invalidate_development_experiment(
        manifest["experiment_id"],
        "common_eligibility_metric_window",
    )
    corrected_manifest = {
        **manifest,
        "experiment_id": "corrected-stage-six-id",
        "execution_source_sha256": "f" * 64,
    }
    correction = register_development_experiment(corrected_manifest)

    assert first["registration_type"] == "new"
    assert first["statistical_budget_consumed"] is True
    assert invalidated["statistical_budget_consumed"] is False
    assert correction["registration_type"] == "correction"
    assert correction["correction_of"] == manifest["experiment_id"]
    assert correction["statistical_budget_consumed"] is False


def test_outputs_contain_only_development_splits(
    monkeypatch,
    tmp_path,
):
    from chanback.backtrader_bollinger import approved_factor_development as module

    manifest, config, bars = _manifest(monkeypatch)
    monkeypatch.setattr(
        module,
        "run_approved_factor_backtest",
        lambda history_bars, factor_frame, candidate_id, trade_start, params,
        initial_cash, commission_per_share, minimum_commission,
        slippage_bps: BacktraderRunResult(
            [],
            [],
            pd.DataFrame(
                {
                    "ts": [pd.Timestamp(trade_start, tz="UTC")],
                    "equity": [initial_cash],
                }
            ),
            {
                "total_return": 0.0,
                "annualized_return": 0.0,
                "sharpe": 0.0,
                "max_drawdown": 0.0,
                "trade_count": 5,
                "turnover": 0.0,
                "annualized_alpha": 0.1,
                "beta_adjusted_information_ratio": 0.1,
                "volatility_matched_excess_return": 0.1,
            },
        ),
    )
    monkeypatch.setattr(
        module,
        "_evaluate_registered_multiplicity",
        lambda manifest, returns: pd.DataFrame(
            [
                {
                    "candidate_id": candidate_id,
                    "hypothesis_id": candidate_id,
                    "behavior_fingerprint": candidate_id,
                    "raw_p_value": 1.0,
                    "holm_adjusted_p_value": 1.0,
                    "familywise_alpha": 0.1,
                    "reject_incremental_null": False,
                    "observed_mean_daily_increment": 0.0,
                    "observation_count": 10,
                }
                for candidate_id in REGISTERED_CANDIDATE_IDS
                if candidate_id != "baseline"
            ]
        ),
    )
    payload = run_development_experiment(bars, config, manifest)
    event = {
        "registration_type": "new",
        "statistical_budget_consumed": True,
    }
    completion = {"holdout_accessed": False}
    write_development_outputs(
        tmp_path,
        payload,
        {"bar_count": len(bars), "holdout_rows_loaded": 0},
        event,
        completion,
    )

    split_metrics = pd.read_csv(tmp_path / "split_metrics.csv")
    snapshot = json.loads(
        (tmp_path / "development_result_snapshot.json").read_text()
    )
    assert set(split_metrics["split"]) == {"train", "validation"}
    assert snapshot["selection_splits"] == ["train", "validation"]
    assert snapshot["holdout_accessed"] is False
    assert snapshot["holdout_metrics_emitted"] is False
    assert (tmp_path / "report.md").exists()


def test_stage_six_cli_has_no_holdout_or_ledger_overrides():
    result = runner.invoke(
        app,
        ["run-backtrader-approved-factor-development", "--help"],
    )

    assert result.exit_code == 0
    help_text = re.sub(r"\x1b\[[0-9;]*m", "", result.stdout)
    assert "--input" in help_text
    assert "--config" in help_text
    assert "--out" in help_text
    assert "--start" not in help_text
    assert "--end" not in help_text
    assert "--provider" not in help_text
    assert "--ledger" not in help_text
    assert "--symbol" not in help_text
