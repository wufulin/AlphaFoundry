# Backtrader TSLA Bollinger Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 基于 Alpaca Markets 数据新增独立 Backtrader TSLA 布林带突破研究流水线，输出参数优化、样本内外验证、基准对比和可复现报告。

**Architecture:** 新增 `chanback.backtrader_bollinger` 包承载数据适配、策略、Backtrader runner、指标、优化、基准和报告；现有缠论 `pipeline.py`、`chanback.backtest` 和 `chanback.chanlun` 不接入 Backtrader。CLI 只新增独立命令，并复用已有 provider、schema、RTH 过滤和重采样工具。

**Tech Stack:** Python 3.11, pandas, numpy, backtrader, typer, pyyaml, exchange-calendars, pytest, Alpaca SDK optional extra。

---

## File Structure

- Modify `pyproject.toml`: 加入 `backtrader` 运行依赖。
- Modify `uv.lock`: 通过 `uv lock` 或 `uv sync` 刷新锁文件。
- Modify `src/chanback/data/providers.py`: 让 `AlpacaProvider` 支持 `timeframe` 和 `adjustment` 参数，保持原默认值兼容。
- Modify `src/chanback/cli.py`: 新增 `run-backtrader-bollinger` 命令。
- Create `configs/tsla_backtrader_bollinger.yml`: 默认数据、策略、成本、优化、基准和报告配置。
- Create `src/chanback/backtrader_bollinger/__init__.py`: 包入口。
- Create `src/chanback/backtrader_bollinger/config.py`: 配置解析、默认值合并、参数网格展开。
- Create `src/chanback/backtrader_bollinger/data.py`: Alpaca 缓存读取/拉取、RTH 过滤、重采样、数据质量诊断。
- Create `src/chanback/backtrader_bollinger/strategy.py`: Backtrader 策略和信号记录。
- Create `src/chanback/backtrader_bollinger/metrics.py`: 指标计算。
- Create `src/chanback/backtrader_bollinger/runner.py`: 单次策略、消融、基准和分段回测。
- Create `src/chanback/backtrader_bollinger/optimize.py`: 训练/验证选择、样本外运行、敏感性分析。
- Create `src/chanback/backtrader_bollinger/report.py`: 结果文件和 `report.md` 写出。
- Create `tests/backtrader_bollinger/test_config.py`: 配置和参数网格测试。
- Create `tests/backtrader_bollinger/test_data.py`: Alpaca 数据路径、时区、RTH、重采样、质量诊断测试。
- Create `tests/backtrader_bollinger/test_strategy.py`: 上/下轨突破、成交量确认、做空开关、风控测试。
- Create `tests/backtrader_bollinger/test_runner_metrics.py`: Backtrader runner、交易、权益、指标和成本测试。
- Create `tests/backtrader_bollinger/test_optimize_report_cli.py`: 优化、基准、输出文件和 CLI 测试。
- Modify `docs/architecture.md`: 增加 Backtrader Bollinger 独立路径。
- Modify `README.md`: 增加最小运行示例和 Alpaca 环境变量说明。

---

### Task 1: Dependency, Config, and Package Skeleton

**Files:**
- Modify: `pyproject.toml`
- Modify: `uv.lock`
- Create: `configs/tsla_backtrader_bollinger.yml`
- Create: `src/chanback/backtrader_bollinger/__init__.py`
- Create: `src/chanback/backtrader_bollinger/config.py`
- Test: `tests/backtrader_bollinger/test_config.py`

- [ ] **Step 1: Write failing config tests**

Create `tests/backtrader_bollinger/test_config.py`:

```python
from pathlib import Path

import yaml

from chanback.backtrader_bollinger.config import (
    DEFAULT_SPLITS,
    BollingerConfig,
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
    assert cfg.costs.slippage_bps > 0
    assert cfg.splits == DEFAULT_SPLITS


def test_param_grid_expands_named_parameters(tmp_path: Path):
    raw = {
        "symbol": "TSLA",
        "data": {"provider": "alpaca", "input_timeframe": "1Min", "target_timeframe": "1D", "rth_only": True, "adjustment": "split"},
        "portfolio": {"initial_cash": 100000, "risk_per_trade": 0.01, "max_position_pct": 0.95, "min_trade_shares": 1},
        "costs": {"commission_per_share": 0.0, "minimum_commission": 0.0, "slippage_bps": 2},
        "strategy": {"allow_short": True, "breakout_buffer_bps": 0, "volume_winsorize_quantile": None},
        "risk": {"max_holding_days": 30, "atr_period": 14, "stop_loss_atr": 2.0, "trailing_atr": 3.0, "take_profit_atr": None},
        "optimization": {
            "grid": {"bb_period": [20, 30], "bb_devfactor": [2.0], "bandwidth_lookback": [120], "bandwidth_quantile": [0.1], "volume_sma_period": [20], "volume_multiplier": [1.2, 1.5]},
            "constraints": {"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20},
            "objective": "validation_risk_adjusted_excess",
        },
        "benchmarks": {"run_buy_hold": True, "run_no_volume": True, "run_no_bandwidth": True, "run_donchian": True, "donchian_period": 55},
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
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_config.py -q
```

Expected: FAIL because `chanback.backtrader_bollinger.config` does not exist.

- [ ] **Step 3: Add dependency and config implementation**

Modify `pyproject.toml` dependencies:

```toml
dependencies = [
    "backtrader>=1.9.78",
    "exchange-calendars>=4.5",
    "numpy>=1.26",
    "pandas>=2.2",
    "plotly>=5.20",
    "pyarrow>=15.0",
    "pyyaml>=6.0",
    "typer>=0.12",
]
```

Run:

```bash
env UV_CACHE_DIR=/private/tmp/czsc-uv-cache uv lock
```

If network is blocked, rerun with approved network access and the same `UV_CACHE_DIR`.

Create `configs/tsla_backtrader_bollinger.yml`:

```yaml
symbol: TSLA
data:
  provider: alpaca
  input_timeframe: 1Min
  target_timeframe: 1D
  rth_only: true
  adjustment: split
  extended_hours: false
portfolio:
  initial_cash: 100000
  risk_per_trade: 0.01
  max_position_pct: 0.95
  min_trade_shares: 1
costs:
  commission_per_share: 0.0
  minimum_commission: 0.0
  slippage_bps: 2
strategy:
  allow_short: true
  breakout_buffer_bps: 0
  volume_winsorize_quantile: null
risk:
  max_holding_days: 30
  atr_period: 14
  stop_loss_atr: 2.0
  trailing_atr: 3.0
  take_profit_atr: null
optimization:
  grid:
    bb_period: [15, 20, 30]
    bb_devfactor: [1.8, 2.0, 2.2]
    bandwidth_lookback: [90, 120]
    bandwidth_quantile: [0.1, 0.15]
    volume_sma_period: [20]
    volume_multiplier: [1.1, 1.2, 1.5]
  constraints:
    max_drawdown: -0.35
    min_trades: 3
    max_turnover: 20
  objective: validation_risk_adjusted_excess
benchmarks:
  run_buy_hold: true
  run_no_volume: true
  run_no_bandwidth: true
  run_donchian: true
  donchian_period: 55
report:
  max_signal_rows: 200
```

Create `src/chanback/backtrader_bollinger/__init__.py`:

```python
from __future__ import annotations

__all__ = ["__version__"]

__version__ = "0.1.0"
```

Create `src/chanback/backtrader_bollinger/config.py` with dataclasses for `DataConfig`, `PortfolioConfig`, `CostConfig`, `StrategyConfig`, `RiskConfig`, `OptimizationConfig`, `BenchmarkConfig`, `ReportConfig`, `BollingerConfig`, plus:

```python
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
```

Implement `load_bollinger_config(path: Path) -> BollingerConfig` and `expand_param_grid(grid: dict[str, list]) -> list[dict]`.

- [ ] **Step 4: Run config tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_config.py -q
```

Expected: PASS.

- [ ] **Step 5: Commit Task 1**

```bash
git add pyproject.toml uv.lock configs/tsla_backtrader_bollinger.yml src/chanback/backtrader_bollinger tests/backtrader_bollinger/test_config.py
git commit -m "feat(backtrader): add bollinger config skeleton"
```

---

### Task 2: Alpaca Data Preparation and Quality Diagnostics

**Files:**
- Modify: `src/chanback/data/providers.py`
- Create: `src/chanback/backtrader_bollinger/data.py`
- Test: `tests/backtrader_bollinger/test_data.py`

- [ ] **Step 1: Write failing data tests**

Create `tests/backtrader_bollinger/test_data.py`:

```python
from pathlib import Path

import pandas as pd

from chanback.backtrader_bollinger.config import DataConfig
from chanback.backtrader_bollinger.data import (
    DataQuality,
    load_or_fetch_bars,
    prepare_backtrader_bars,
)
from chanback.data.providers import AlpacaProvider


def _minute_rows() -> pd.DataFrame:
    ts = pd.to_datetime(
        [
            "2020-01-02T13:00:00Z",
            "2020-01-02T14:30:00Z",
            "2020-01-02T14:31:00Z",
            "2020-01-02T21:00:00Z",
            "2020-01-03T14:30:00Z",
            "2020-01-03T14:31:00Z",
        ],
        utc=True,
    )
    return pd.DataFrame(
        {
            "symbol": ["TSLA"] * len(ts),
            "ts": ts,
            "open": [99, 100, 101, 999, 102, 103],
            "high": [100, 102, 103, 1000, 104, 105],
            "low": [98, 99, 100, 998, 101, 102],
            "close": [99, 101, 102, 999, 103, 104],
            "volume": [10, 100, 200, 9999, 300, 400],
        }
    )


def test_alpaca_provider_keeps_existing_defaults():
    provider = AlpacaProvider("key", "secret")

    assert provider.timeframe == "1Min"
    assert provider.adjustment == "split"


def test_prepare_backtrader_bars_filters_rth_and_resamples_daily():
    cfg = DataConfig(provider="alpaca", input_timeframe="1Min", target_timeframe="1D", rth_only=True, adjustment="split", extended_hours=False)

    bars, quality = prepare_backtrader_bars(_minute_rows(), "TSLA", cfg)

    assert list(bars.columns)[:6] == ["symbol", "ts", "open", "high", "low", "close"]
    assert len(bars) == 2
    assert bars.iloc[0]["open"] == 100
    assert bars.iloc[0]["close"] == 102
    assert bars.iloc[0]["volume"] == 300
    assert isinstance(quality, DataQuality)
    assert quality.symbol == "TSLA"
    assert quality.rth_only is True
    assert quality.duplicate_timestamps == 0


def test_load_or_fetch_reads_cache_without_network(tmp_path: Path):
    src = tmp_path / "bars.parquet"
    _minute_rows().to_parquet(src)
    cfg = DataConfig(provider="alpaca", input_timeframe="1Min", target_timeframe="1D", rth_only=True, adjustment="split", extended_hours=False)

    bars, metadata = load_or_fetch_bars(input_path=src, cache_path=None, symbol="TSLA", start=None, end=None, data_config=cfg)

    assert len(bars) == len(_minute_rows())
    assert metadata["data_source"] == "alpaca-cache"
    assert metadata["cache_path"] == str(src)
    assert metadata["adjustment"] == "split"
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_data.py -q
```

Expected: FAIL because `backtrader_bollinger.data` does not exist and `AlpacaProvider` has no `timeframe` attribute.

- [ ] **Step 3: Extend AlpacaProvider compatibly**

Modify `src/chanback/data/providers.py`:

```python
class AlpacaProvider:
    def __init__(self, key_id: str, secret_key: str, timeframe: str = "1Min", adjustment: str = "split"):
        from alpaca.data.historical import StockHistoricalDataClient

        self.client = StockHistoricalDataClient(key_id, secret_key)
        self.timeframe = timeframe
        self.adjustment = adjustment
```

Add an internal helper mapping:

```python
def _alpaca_timeframe(value: str):
    from alpaca.data.timeframe import TimeFrame

    normalized = value.lower()
    if normalized in {"1min", "1minute", "minute"}:
        return TimeFrame.Minute
    if normalized in {"1d", "1day", "day"}:
        return TimeFrame.Day
    raise ValueError(f"unsupported Alpaca timeframe: {value}")
```

Use `timeframe=_alpaca_timeframe(self.timeframe)` and `adjustment=self.adjustment` in `StockBarsRequest`.

- [ ] **Step 4: Implement data module**

Create `src/chanback/backtrader_bollinger/data.py` with:

```python
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import pandas as pd

from chanback.backtrader_bollinger.config import DataConfig
from chanback.data.calendar import filter_regular_hours
from chanback.data.providers import AlpacaProvider, CsvProvider
from chanback.data.resample import resample_daily, resample_ohlcv
from chanback.data.schema import normalize_bars


@dataclass(frozen=True)
class DataQuality:
    symbol: str
    start: str
    end: str
    bar_count: int
    duplicate_timestamps: int
    null_ohlcv_cells: int
    rth_only: bool
    input_timeframe: str
    target_timeframe: str

    def to_dict(self) -> dict:
        return asdict(self)
```

Implement two functions with exact signatures:

- `load_or_fetch_bars(input_path: Path | None, cache_path: Path | None, symbol: str, start: str | None, end: str | None, data_config: DataConfig) -> tuple[pd.DataFrame, dict]`
- `prepare_backtrader_bars(raw: pd.DataFrame, symbol: str, data_config: DataConfig) -> tuple[pd.DataFrame, DataQuality]`

Required behavior:
- `input_path` reads parquet/csv via `CsvProvider`.
- no `input_path` requires `provider == "alpaca"` and uses `APCA_API_KEY_ID` / `APCA_API_SECRET_KEY`.
- cache writes parquet when `cache_path` is provided.
- `prepare_backtrader_bars` normalizes bars, filters symbol, applies RTH for intraday when configured, resamples to `1D` with `resample_daily`, and returns quality diagnostics.

- [ ] **Step 5: Run data tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_data.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit Task 2**

```bash
git add src/chanback/data/providers.py src/chanback/backtrader_bollinger/data.py tests/backtrader_bollinger/test_data.py
git commit -m "feat(backtrader): prepare Alpaca bars"
```

---

### Task 3: Backtrader Bollinger Strategy Signals and Risk Controls

**Files:**
- Create: `src/chanback/backtrader_bollinger/strategy.py`
- Test: `tests/backtrader_bollinger/test_strategy.py`

- [ ] **Step 1: Write failing strategy tests**

Create `tests/backtrader_bollinger/test_strategy.py`:

```python
import pandas as pd

from chanback.backtrader_bollinger.runner import run_single_backtest


def _breakout_bars(direction: str = "long", volume_ok: bool = True) -> pd.DataFrame:
    rows = []
    price = 100.0
    for i in range(80):
        ts = pd.Timestamp("2020-01-02", tz="UTC") + pd.Timedelta(days=i)
        if i < 60:
            close = 100.0 + (i % 3 - 1) * 0.1
        elif direction == "long":
            close = price + (i - 59) * 2.0
        else:
            close = price - (i - 59) * 2.0
        volume = 5000 if i == 61 and volume_ok else 1000
        rows.append({"symbol": "TSLA", "ts": ts, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": volume})
    return pd.DataFrame(rows)


def _params(**overrides):
    params = {
        "bb_period": 20,
        "bb_devfactor": 1.5,
        "bandwidth_lookback": 30,
        "bandwidth_quantile": 0.25,
        "volume_sma_period": 20,
        "volume_multiplier": 1.2,
        "atr_period": 14,
        "stop_loss_atr": 2.0,
        "trailing_atr": 3.0,
        "take_profit_atr": None,
        "max_holding_days": 20,
        "breakout_buffer_bps": 0,
        "risk_per_trade": 0.01,
        "max_position_pct": 0.95,
        "allow_short": True,
    }
    params.update(overrides)
    return params


def test_upper_breakout_with_volume_enters_long():
    result = run_single_backtest(_breakout_bars("long", True), _params(), initial_cash=100000, commission_per_share=0, minimum_commission=0, slippage_bps=0)

    assert any(t["side"] == "long" for t in result.trades)
    assert any(s["signal_type"] == "long_entry" for s in result.signals)


def test_lower_breakout_with_short_enabled_enters_short():
    result = run_single_backtest(_breakout_bars("short", True), _params(), initial_cash=100000, commission_per_share=0, minimum_commission=0, slippage_bps=0)

    assert any(t["side"] == "short" for t in result.trades)
    assert any(s["signal_type"] == "short_entry" for s in result.signals)


def test_lower_breakout_with_short_disabled_records_rejected_signal():
    result = run_single_backtest(_breakout_bars("short", True), _params(allow_short=False), initial_cash=100000, commission_per_share=0, minimum_commission=0, slippage_bps=0)

    assert not any(t["side"] == "short" for t in result.trades)
    assert any(s["signal_type"] == "short_rejected" for s in result.signals)


def test_volume_filter_blocks_breakout():
    result = run_single_backtest(_breakout_bars("long", False), _params(), initial_cash=100000, commission_per_share=0, minimum_commission=0, slippage_bps=0)

    assert result.trades == []
    assert any(s["signal_type"] == "volume_rejected" for s in result.signals)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_strategy.py -q
```

Expected: FAIL because `runner.py` and `strategy.py` do not exist.

- [ ] **Step 3: Implement strategy**

Create `src/chanback/backtrader_bollinger/strategy.py`:

```python
from __future__ import annotations

import math

import backtrader as bt
import numpy as np


class BollingerBandwidthStrategy(bt.Strategy):
    params = dict(
        bb_period=20,
        bb_devfactor=2.0,
        bandwidth_lookback=120,
        bandwidth_quantile=0.10,
        volume_sma_period=20,
        volume_multiplier=1.2,
        volume_winsorize_quantile=None,
        atr_period=14,
        stop_loss_atr=2.0,
        trailing_atr=3.0,
        take_profit_atr=None,
        max_holding_days=30,
        breakout_buffer_bps=0,
        risk_per_trade=0.01,
        max_position_pct=0.95,
        min_trade_shares=1,
        allow_short=True,
    )
```

In `__init__`, create Bollinger Bands, ATR, volume SMA, and arrays for prior bandwidth values. In `next`, compute the previous-window bandwidth quantile from stored values, confirm current close breakouts, apply volume confirmation, submit market orders that execute on the next bar, update trailing stops, and append dictionaries to `self.signals`. Implement `notify_order` and `notify_trade` to append filled trade dictionaries with `side`, `entry_ts`, `exit_ts`, `entry_price`, `exit_price`, `pnl`, `size`, and `exit_reason`.

- [ ] **Step 4: Add minimal runner used by strategy tests**

Create `src/chanback/backtrader_bollinger/runner.py` with a `BacktraderRunResult` dataclass and `run_single_backtest` that:
- receives prepared daily bars,
- creates a `bt.feeds.PandasData` feed indexed by `ts`,
- sets cash, commission, and slippage,
- adds `BollingerBandwidthStrategy`,
- runs Cerebro,
- returns trades, signals, and equity curve.

- [ ] **Step 5: Run strategy tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_strategy.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit Task 3**

```bash
git add src/chanback/backtrader_bollinger/strategy.py src/chanback/backtrader_bollinger/runner.py tests/backtrader_bollinger/test_strategy.py
git commit -m "feat(backtrader): add bollinger breakout strategy"
```

---

### Task 4: Metrics, Costs, and Baselines

**Files:**
- Create: `src/chanback/backtrader_bollinger/metrics.py`
- Modify: `src/chanback/backtrader_bollinger/runner.py`
- Test: `tests/backtrader_bollinger/test_runner_metrics.py`

- [ ] **Step 1: Write failing metrics tests**

Create `tests/backtrader_bollinger/test_runner_metrics.py`:

```python
import pandas as pd

from chanback.backtrader_bollinger.metrics import compute_strategy_metrics
from chanback.backtrader_bollinger.runner import run_benchmark, run_single_backtest


def _trend_bars() -> pd.DataFrame:
    rows = []
    for i in range(120):
        close = 50 + i * 0.5
        ts = pd.Timestamp("2020-01-02", tz="UTC") + pd.Timedelta(days=i)
        rows.append({"symbol": "TSLA", "ts": ts, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 10000})
    return pd.DataFrame(rows)


def test_metrics_include_required_fields():
    equity = pd.Series([100000, 101000, 99000, 105000], index=pd.date_range("2020-01-01", periods=4, tz="UTC"))
    trades = [{"pnl": 1000, "gross_value": 50000, "side": "long"}, {"pnl": -500, "gross_value": 40000, "side": "short"}]

    metrics = compute_strategy_metrics(equity, trades, _trend_bars(), 100000, commission_paid=2.0, slippage_paid=5.0)

    for key in ("annual_return", "total_return", "max_drawdown", "sharpe", "calmar", "win_rate", "profit_factor", "trade_count", "turnover", "buy_hold_return"):
        assert key in metrics
    assert metrics["trade_count"] == 2
    assert metrics["commission_paid"] == 2.0
    assert metrics["slippage_paid"] == 5.0


def test_buy_hold_benchmark_uses_same_initial_cash():
    result = run_benchmark("buy_hold", _trend_bars(), initial_cash=100000, commission_per_share=0, minimum_commission=0, slippage_bps=0)

    assert result.metrics["ending_equity"] > 100000
    assert result.metrics["trade_count"] == 1
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_runner_metrics.py -q
```

Expected: FAIL because metrics and benchmark functions do not exist.

- [ ] **Step 3: Implement metrics**

Create `src/chanback/backtrader_bollinger/metrics.py` with `compute_strategy_metrics(equity: pd.Series, trades: list[dict], bars: pd.DataFrame, initial_cash: float, commission_paid: float, slippage_paid: float) -> dict`.

The returned dict must include `annual_return`, `total_return`, `ending_equity`, `max_drawdown`, `sharpe`, `calmar`, `win_rate`, `profit_factor`, `average_pnl`, `average_holding_days`, `trade_count`, `turnover`, `commission_paid`, `slippage_paid`, `buy_hold_return`, `excess_return`, and `information_ratio`.

- [ ] **Step 4: Implement baselines in runner**

Modify `runner.py` to add `run_benchmark(name: str, bars: pd.DataFrame, initial_cash: float, commission_per_share: float, minimum_commission: float, slippage_bps: int, donchian_period: int = 55) -> BacktraderRunResult`.

The implementation must support `buy_hold`, `no_volume`, `no_bandwidth`, and `donchian`, and must raise `ValueError(f"unknown benchmark: {name}")` for other names.

- [ ] **Step 5: Run metrics tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_runner_metrics.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit Task 4**

```bash
git add src/chanback/backtrader_bollinger/metrics.py src/chanback/backtrader_bollinger/runner.py tests/backtrader_bollinger/test_runner_metrics.py
git commit -m "feat(backtrader): add metrics and benchmarks"
```

---

### Task 5: Optimization, Splits, and Sensitivity

**Files:**
- Create: `src/chanback/backtrader_bollinger/optimize.py`
- Modify: `src/chanback/backtrader_bollinger/runner.py`
- Test: `tests/backtrader_bollinger/test_optimize_report_cli.py`

- [ ] **Step 1: Write failing optimization tests**

Append to `tests/backtrader_bollinger/test_optimize_report_cli.py`:

```python
import pandas as pd

from chanback.backtrader_bollinger.optimize import choose_best_params, split_bars, run_optimization


def _multi_year_bars() -> pd.DataFrame:
    rows = []
    for i, ts in enumerate(pd.date_range("2015-01-02", "2024-03-31", freq="B", tz="UTC")):
        close = 100 + i * 0.03 + (i % 20) * 0.02
        rows.append({"symbol": "TSLA", "ts": ts, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 10000 + (i % 5) * 1000})
    return pd.DataFrame(rows)


def test_split_bars_uses_fixed_train_validation_test_forward_dates():
    splits = split_bars(_multi_year_bars())

    assert splits["train"]["ts"].min().year == 2015
    assert splits["validation"]["ts"].min().year == 2020
    assert splits["test"]["ts"].min().year == 2022
    assert splits["forward"]["ts"].min().year == 2024


def test_choose_best_params_uses_validation_and_constraints():
    rows = [
        {"params_id": "overfit", "validation_sharpe": 3.0, "validation_excess_return": 0.2, "validation_max_drawdown": -0.60, "validation_trade_count": 10, "validation_turnover": 3},
        {"params_id": "thin", "validation_sharpe": 2.5, "validation_excess_return": 0.1, "validation_max_drawdown": -0.10, "validation_trade_count": 1, "validation_turnover": 1},
        {"params_id": "robust", "validation_sharpe": 1.2, "validation_excess_return": 0.08, "validation_max_drawdown": -0.12, "validation_trade_count": 8, "validation_turnover": 2},
    ]

    best = choose_best_params(rows, constraints={"max_drawdown": -0.35, "min_trades": 3, "max_turnover": 20})

    assert best["params_id"] == "robust"
    assert best["passes_constraints"] is True
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_optimize_report_cli.py::test_split_bars_uses_fixed_train_validation_test_forward_dates tests/backtrader_bollinger/test_optimize_report_cli.py::test_choose_best_params_uses_validation_and_constraints -q
```

Expected: FAIL because `optimize.py` does not exist.

- [ ] **Step 3: Implement optimize module**

Create `src/chanback/backtrader_bollinger/optimize.py` with these functions:

- `split_bars(bars: pd.DataFrame) -> dict[str, pd.DataFrame]`
- `choose_best_params(rows: list[dict], constraints: dict) -> dict`
- `run_optimization(bars: pd.DataFrame, config: BollingerConfig) -> dict`
- `build_sensitivity(best_params: dict, all_results: pd.DataFrame) -> pd.DataFrame`

Use only train and validation for ranking. Store test and forward metrics after best params are selected. `choose_best_params` must sort passing rows by validation score descending and must mark the returned row with `passes_constraints=True`.

- [ ] **Step 4: Run optimization tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_optimize_report_cli.py -q
```

Expected: PASS for optimization tests, remaining report/CLI tests will be added in Task 6.

- [ ] **Step 5: Commit Task 5**

```bash
git add src/chanback/backtrader_bollinger/optimize.py src/chanback/backtrader_bollinger/runner.py tests/backtrader_bollinger/test_optimize_report_cli.py
git commit -m "feat(backtrader): add walk-forward optimization"
```

---

### Task 6: Report Writer and CLI Pipeline

**Files:**
- Create: `src/chanback/backtrader_bollinger/report.py`
- Modify: `src/chanback/cli.py`
- Modify: `src/chanback/backtrader_bollinger/runner.py`
- Test: `tests/backtrader_bollinger/test_optimize_report_cli.py`

- [ ] **Step 1: Write failing output and CLI tests**

Append to `tests/backtrader_bollinger/test_optimize_report_cli.py`:

```python
import json
from pathlib import Path

from typer.testing import CliRunner

from chanback.cli import app
from chanback.backtrader_bollinger.report import write_research_outputs


def test_write_research_outputs_creates_required_files(tmp_path: Path):
    payload = {
        "metadata": {"symbol": "TSLA", "data_source": "alpaca-cache", "target_timeframe": "1D", "costs_included": True},
        "data_quality": [{"segment": "2015-2019", "bar_count": 10}],
        "best_params": {"bb_period": 20},
        "optimization_results": [{"params_id": "p1", "validation_sharpe": 1.0}],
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

    for name in ("metadata.json", "data_quality.csv", "best_params.json", "optimization_results.csv", "sensitivity.csv", "split_metrics.csv", "segment_metrics.csv", "benchmark_metrics.csv", "equity_curve.csv", "drawdown_curve.csv", "trades.csv", "signals.csv", "report.md"):
        assert (tmp_path / name).exists()
    assert json.loads((tmp_path / "metadata.json").read_text())["symbol"] == "TSLA"


def test_cli_runs_from_cached_alpaca_file(tmp_path: Path):
    bars = _multi_year_bars()
    src = tmp_path / "alpaca_tsla.parquet"
    out = tmp_path / "out"
    bars.to_parquet(src)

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
            "configs/tsla_backtrader_bollinger.yml",
        ],
    )

    assert res.exit_code == 0, res.output
    assert (out / "metadata.json").exists()
    assert (out / "best_params.json").exists()
    assert (out / "report.md").exists()
```

- [ ] **Step 2: Run tests to verify failure**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_optimize_report_cli.py -q
```

Expected: FAIL because report writer and CLI command do not exist.

- [ ] **Step 3: Implement report writer**

Create `src/chanback/backtrader_bollinger/report.py` with:

- `write_research_outputs(payload: dict, output_dir: Path) -> None`
- `build_markdown_report(payload: dict) -> str`

Write JSON via `json.dumps(payload_section, ensure_ascii=False, indent=2)`, CSV via pandas DataFrame, and `report.md` with sections: metadata, best params, split performance, benchmark comparison, robustness, market-state notes, conclusion.

- [ ] **Step 4: Implement CLI command**

Modify `src/chanback/cli.py` to import and add:

```python
@app.command("run-backtrader-bollinger")
def run_backtrader_bollinger_cmd(
    input_path: Path | None = typer.Option(None, "--input", "--input-path"),
    symbol: str = typer.Option("TSLA"),
    start: str | None = typer.Option(None),
    end: str | None = typer.Option(None),
    provider: str = typer.Option("alpaca"),
    cache_path: Path | None = typer.Option(None, "--cache", "--cache-path"),
    out: Path = typer.Option(Path("outputs/tsla_backtrader_bollinger")),
    config_path: Path = typer.Option(Path("configs/tsla_backtrader_bollinger.yml"), "--config"),
) -> None:
    config = load_bollinger_config(config_path)
    raw_bars, metadata = load_or_fetch_bars(input_path, cache_path, symbol, start, end, config.data)
    bars, data_quality = prepare_backtrader_bars(raw_bars, symbol, config.data)
    payload = run_research_pipeline(bars, config, metadata, data_quality)
    write_research_outputs(payload, out)
    typer.echo(f"wrote {out} best={payload['best_params'].get('params_id', '')} test_sharpe={payload.get('test_sharpe', '')}")
```

The command loads config, calls `load_or_fetch_bars`, `prepare_backtrader_bars`, `run_research_pipeline`, `write_research_outputs`, and prints `wrote <out> best=<params_id> test_sharpe=<value>`.

- [ ] **Step 5: Run report and CLI tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger/test_optimize_report_cli.py -q
```

Expected: PASS.

- [ ] **Step 6: Commit Task 6**

```bash
git add src/chanback/cli.py src/chanback/backtrader_bollinger/report.py src/chanback/backtrader_bollinger/runner.py tests/backtrader_bollinger/test_optimize_report_cli.py
git commit -m "feat(backtrader): add research report CLI"
```

---

### Task 7: Architecture Docs, README, and Final Verification

**Files:**
- Modify: `docs/architecture.md`
- Modify: `README.md`

- [ ] **Step 1: Update architecture documentation**

Modify `docs/architecture.md` to add a section `Backtrader TSLA 布林带研究路径` with:

```markdown
## Backtrader TSLA 布林带研究路径

### 变更

新增 `chanback.backtrader_bollinger`，作为独立于缠论 pipeline 的 Backtrader 研究流水线。

### 数据流

AlpacaProvider/CsvProvider -> normalize_bars -> filter_regular_hours -> resample_daily/resample_ohlcv -> Backtrader feed -> BollingerBandwidthStrategy -> optimization/baselines -> report outputs.

### 模块边界

- `chanback.backtrader_bollinger.data`: Alpaca 缓存读取、RTH 过滤、重采样、数据质量。
- `chanback.backtrader_bollinger.strategy`: Backtrader 策略和信号。
- `chanback.backtrader_bollinger.runner`: 单次回测和基准。
- `chanback.backtrader_bollinger.optimize`: 参数选择、样本拆分、敏感性。
- `chanback.backtrader_bollinger.report`: 输出文件和人可读报告。

### 风险与假设

报告记录 symbol、时间范围、K 线周期、Alpaca 数据来源、复权口径、RTH 过滤、成本和滑点；样本外结果不得用于参数选择。
```

- [ ] **Step 2: Update README**

Add:

```markdown
## Backtrader Bollinger TSLA Research

```sh
export APCA_API_KEY_ID=<your_key_id>
export APCA_API_SECRET_KEY=<your_secret_key>
chanback run-backtrader-bollinger \
  --symbol TSLA \
  --start 2015-01-01 \
  --end 2026-06-29 \
  --provider alpaca \
  --cache data/cache/TSLA_1m.parquet \
  --out outputs/tsla_backtrader_bollinger \
  --config configs/tsla_backtrader_bollinger.yml
```

For fully reproducible offline runs, pass `--input data/cache/TSLA_1m.parquet`.
```

- [ ] **Step 3: Run targeted tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest tests/backtrader_bollinger -q
```

Expected: PASS.

- [ ] **Step 4: Run full regression tests**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m pytest -q
```

Expected: PASS, including existing 47 tests and new Backtrader Bollinger tests.

- [ ] **Step 5: Run CLI smoke with synthetic cache**

Create a temporary parquet fixture through a short Python one-liner under `/private/tmp`, then run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/chanback run-backtrader-bollinger \
  --input /private/tmp/tsla_bollinger_smoke.parquet \
  --symbol TSLA \
  --out /private/tmp/tsla_backtrader_bollinger_out \
  --config configs/tsla_backtrader_bollinger.yml
```

Expected: command exits 0 and `/private/tmp/tsla_backtrader_bollinger_out/report.md` exists.

- [ ] **Step 6: Check formatting/import health**

Run:

```bash
/Users/wufulin/Documents/code/czsc/.venv/bin/python -m compileall src tests
```

Expected: PASS.

- [ ] **Step 7: Commit docs and verification updates**

```bash
git add docs/architecture.md README.md
git commit -m "docs(backtrader): document bollinger research path"
```

- [ ] **Step 8: Final status check**

Run:

```bash
git status --short
git log --oneline -8
```

Expected: clean worktree, recent commits correspond to Tasks 1-7.
