from __future__ import annotations

from dataclasses import dataclass, field
from itertools import product
from pathlib import Path
from typing import Any

import yaml

DEFAULT_SPLITS = {
    "train": ("2015-01-01", "2019-12-31"),
    "validation": ("2020-01-01", "2021-12-31"),
    "test": ("2022-01-01", "2023-12-31"),
    "forward": ("2024-01-01", "2026-12-31"),
}

SEGMENTS = {
    "2015-2019": ("2015-01-01", "2019-12-31"),
    "2020-2021": ("2020-01-01", "2021-12-31"),
    "2022-2023": ("2022-01-01", "2023-12-31"),
    "2024-2026": ("2024-01-01", "2026-12-31"),
}


@dataclass(frozen=True)
class DataConfig:
    provider: str = "alpaca"
    input_timeframe: str = "1Min"
    target_timeframe: str = "1D"
    rth_only: bool = True
    adjustment: str = "split"
    extended_hours: bool = False


@dataclass(frozen=True)
class PortfolioConfig:
    initial_cash: float = 100000.0
    risk_per_trade: float = 0.01
    max_position_pct: float = 0.95
    min_trade_shares: int = 1


@dataclass(frozen=True)
class CostConfig:
    commission_per_share: float = 0.0
    minimum_commission: float = 0.0
    slippage_bps: int = 2
    slippage_scenarios_bps: tuple[int, ...] = (2, 5, 10)

    def __post_init__(self) -> None:
        scenarios = tuple(dict.fromkeys(int(value) for value in self.slippage_scenarios_bps))
        if self.slippage_bps < 0 or any(value < 0 for value in scenarios):
            raise ValueError("slippage bps values must be non-negative")
        object.__setattr__(self, "slippage_scenarios_bps", scenarios)


@dataclass(frozen=True)
class StrategyConfig:
    allow_short: bool = True
    breakout_buffer_bps: int = 0
    volume_winsorize_quantile: float | None = None
    volume_confirmation: str = "relative"
    volume_zscore_threshold: float = 0.0
    trend_filter: str = "off"
    trend_period: int = 120
    trend_slope_lookback: int = 20

    def __post_init__(self) -> None:
        if self.volume_confirmation not in {"relative", "zscore", "off"}:
            raise ValueError("volume_confirmation must be relative, zscore, or off")
        if self.trend_filter not in {"off", "short_sma", "directional_sma"}:
            raise ValueError("trend_filter must be off, short_sma, or directional_sma")
        if self.volume_zscore_threshold < 0:
            raise ValueError("volume_zscore_threshold must be non-negative")
        if self.trend_period < 2 or self.trend_slope_lookback < 1:
            raise ValueError("trend windows must be positive and trend_period must be at least 2")


@dataclass(frozen=True)
class RiskConfig:
    max_holding_days: int = 30
    atr_period: int = 14
    stop_loss_atr: float = 2.0
    trailing_atr: float = 3.0
    take_profit_atr: float | None = None


@dataclass(frozen=True)
class OptimizationConfig:
    grid: dict[str, list[Any]] = field(default_factory=dict)
    constraints: dict[str, float | int] = field(default_factory=dict)
    objective: str = "development_beta_adjusted_robustness"


@dataclass(frozen=True)
class FactorExperimentConfig:
    enabled: bool = False
    base_params: dict[str, Any] = field(default_factory=dict)
    profiles: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.base_params, dict):
            raise ValueError("factor_experiments.base_params must be a mapping")
        profiles = tuple(str(value) for value in self.profiles)
        if len(set(profiles)) != len(profiles):
            raise ValueError("factor_experiments.profiles must not contain duplicates")
        object.__setattr__(self, "profiles", profiles)


@dataclass(frozen=True)
class BenchmarkConfig:
    run_buy_hold: bool = True
    run_no_volume: bool = True
    run_no_bandwidth: bool = True
    run_long_only: bool = True
    run_donchian: bool = True
    donchian_period: int = 55


@dataclass(frozen=True)
class ReportConfig:
    max_signal_rows: int = 200


@dataclass(frozen=True)
class BollingerConfig:
    symbol: str
    data: DataConfig
    portfolio: PortfolioConfig
    costs: CostConfig
    strategy: StrategyConfig
    risk: RiskConfig
    optimization: OptimizationConfig
    benchmarks: BenchmarkConfig
    report: ReportConfig
    factor_experiments: FactorExperimentConfig = field(default_factory=FactorExperimentConfig)
    splits: dict[str, tuple[str, str]] = field(default_factory=lambda: dict(DEFAULT_SPLITS))
    segments: dict[str, tuple[str, str]] = field(default_factory=lambda: dict(SEGMENTS))


def _section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    value = raw.get(name, {})
    if not isinstance(value, dict):
        raise ValueError(f"{name} section must be a mapping")
    return value


def load_bollinger_config(path: Path) -> BollingerConfig:
    raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError("config root must be a mapping")

    return BollingerConfig(
        symbol=str(raw.get("symbol", "TSLA")),
        data=DataConfig(**_section(raw, "data")),
        portfolio=PortfolioConfig(**_section(raw, "portfolio")),
        costs=CostConfig(**_section(raw, "costs")),
        strategy=StrategyConfig(**_section(raw, "strategy")),
        risk=RiskConfig(**_section(raw, "risk")),
        optimization=OptimizationConfig(**_section(raw, "optimization")),
        factor_experiments=FactorExperimentConfig(**_section(raw, "factor_experiments")),
        benchmarks=BenchmarkConfig(**_section(raw, "benchmarks")),
        report=ReportConfig(**_section(raw, "report")),
    )


def expand_param_grid(grid: dict[str, list[Any]]) -> list[dict[str, Any]]:
    if not grid:
        return []
    names = list(grid)
    values = [grid[name] for name in names]
    return [dict(zip(names, combo, strict=True)) for combo in product(*values)]
