import pandas as pd
import yaml
import json
from typer.testing import CliRunner

from chanback.cli import app
from chanback.backtrader_bollinger.optimize import choose_best_params, split_bars
from chanback.backtrader_bollinger.report import build_markdown_report, write_research_outputs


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


def test_choose_best_params_uses_validation_and_constraints():
    rows = [
        {
            "params_id": "overfit",
            "validation_sharpe": 3.0,
            "validation_excess_return": 0.2,
            "validation_max_drawdown": -0.60,
            "validation_trade_count": 10,
            "validation_turnover": 3,
        },
        {
            "params_id": "thin",
            "validation_sharpe": 2.5,
            "validation_excess_return": 0.1,
            "validation_max_drawdown": -0.10,
            "validation_trade_count": 1,
            "validation_turnover": 1,
        },
        {
            "params_id": "robust",
            "validation_sharpe": 1.2,
            "validation_excess_return": 0.08,
            "validation_max_drawdown": -0.12,
            "validation_trade_count": 8,
            "validation_turnover": 2,
        },
    ]

    best = choose_best_params(rows, constraints={"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20})

    assert best["params_id"] == "robust"
    assert best["passes_constraints"] is True


def test_write_research_outputs_creates_required_files(tmp_path):
    payload = {
        "metadata": {"symbol": "TSLA", "data_source": "alpaca-cache", "target_timeframe": "1D", "costs_included": True},
        "data_quality": [{"segment": "all", "bar_count": 10}],
        "best_params": {"params_id": "p0000", "bb_period": 20},
        "optimization_results": [{"params_id": "p0000", "validation_sharpe": 1.0}],
        "sensitivity": [{"param": "bb_period", "value": 20, "validation_sharpe": 1.0}],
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
                {"split": "test", "sharpe": 0.8, "excess_return": 0.39},
                {"split": "forward", "sharpe": 0.47, "excess_return": -0.49},
            ],
            "benchmark_metrics": [],
        }
    )

    assert "mixed out-of-sample" in report
    assert "forward" in report
    assert "improved out-of-sample" not in report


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
    assert metadata["allow_short"] is True
    assert "volume_winsorize_quantile" in metadata
    assert metadata["stop_loss_atr"] == 2.0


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
        "benchmarks": {"run_buy_hold": True, "run_no_volume": True, "run_no_bandwidth": True, "run_donchian": True, "donchian_period": 55},
        "report": {"max_signal_rows": 200},
    }
