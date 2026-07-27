from pathlib import Path

import pytest
import yaml

from chanback.backtrader_bollinger.config import (
    DEFAULT_SPLITS,
    BollingerConfig,
    StrategyConfig,
    expand_param_grid,
    load_bollinger_config,
)


def test_default_config_file_loads():
    cfg = load_bollinger_config(Path("configs/tsla_backtrader_bollinger.yml"))

    assert cfg.symbol == "TSLA"
    assert cfg.data.provider == "alpaca"
    assert cfg.data.input_timeframe == "1Min"
    assert cfg.data.target_timeframe == "1D"
    assert cfg.data.adjustment == "split"
    assert cfg.strategy.allow_short is True
    assert cfg.strategy.volume_confirmation == "relative"
    assert cfg.strategy.trend_filter == "off"
    assert cfg.costs.slippage_bps > 0
    assert cfg.costs.slippage_scenarios_bps == (2, 5, 10)
    assert cfg.benchmarks.run_long_only is True
    assert cfg.splits == DEFAULT_SPLITS


def test_param_grid_expands_named_parameters(tmp_path: Path):
    raw = {
        "symbol": "TSLA",
        "data": {
            "provider": "alpaca",
            "input_timeframe": "1Min",
            "target_timeframe": "1D",
            "rth_only": True,
            "adjustment": "split",
        },
        "portfolio": {
            "initial_cash": 100000,
            "risk_per_trade": 0.01,
            "max_position_pct": 0.95,
            "min_trade_shares": 1,
        },
        "costs": {
            "commission_per_share": 0.0,
            "minimum_commission": 0.0,
            "slippage_bps": 2,
        },
        "strategy": {
            "allow_short": True,
            "breakout_buffer_bps": 0,
            "volume_winsorize_quantile": None,
        },
        "risk": {
            "max_holding_days": 30,
            "atr_period": 14,
            "stop_loss_atr": 2.0,
            "trailing_atr": 3.0,
            "take_profit_atr": None,
        },
        "optimization": {
            "grid": {
                "bb_period": [20, 30],
                "bb_devfactor": [2.0],
                "bandwidth_lookback": [120],
                "bandwidth_quantile": [0.1],
                "volume_sma_period": [20],
                "volume_multiplier": [1.2, 1.5],
            },
            "constraints": {"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20},
            "objective": "validation_risk_adjusted_excess",
        },
        "benchmarks": {
            "run_buy_hold": True,
            "run_no_volume": True,
            "run_no_bandwidth": True,
            "run_donchian": True,
            "donchian_period": 55,
        },
        "report": {"max_signal_rows": 200},
    }
    path = tmp_path / "cfg.yml"
    path.write_text(yaml.safe_dump(raw), encoding="utf-8")

    cfg = load_bollinger_config(path)
    rows = expand_param_grid(cfg.optimization.grid)

    assert isinstance(cfg, BollingerConfig)
    assert len(rows) == 4
    assert rows[0]["bb_period"] == 20
    assert rows[-1]["volume_multiplier"] == 1.5


def test_strategy_config_rejects_unregistered_factor_modes():
    with pytest.raises(ValueError, match="volume_confirmation"):
        StrategyConfig(volume_confirmation="llm_formula")

    with pytest.raises(ValueError, match="trend_filter"):
        StrategyConfig(trend_filter="future_return")
