"""第二阶段日线管线 smoke 测试。"""
import numpy as np
import pandas as pd

from chanback.pipeline import run_daily_pipeline


def _make_1m_bars(n_days: int = 150, bars_per_day: int = 12) -> pd.DataFrame:
    """合成振荡 1m 数据（足够触发日线 fractal/pen/center）。"""
    rows = []
    rng = np.arange(n_days)
    for d in rng:
        base = 100.0 + 20.0 * np.sin(d / 12.0)  # 振荡产生顶/底分型
        for b in range(bars_per_day):
            ts = pd.Timestamp("2020-01-02", tz="UTC") + pd.Timedelta(days=int(d)) + pd.Timedelta(hours=14, minutes=30) + pd.Timedelta(minutes=int(b) * 30)
            close = float(base + b * 0.05)
            rows.append({"symbol": "TSLA", "ts": ts, "open": close, "high": close + 0.5, "low": close - 0.5, "close": close, "volume": 1000})
    return pd.DataFrame(rows)


def _cfg() -> dict:
    return {
        "symbol": "TSLA",
        "portfolio": {"initial_cash": 100000.0, "risk_per_trade": 0.01},
        "costs": {"slippage_bps": 1, "gap_slip_bps": 5, "commission_per_share": 0.005, "minimum_commission": 1.0},
        "chanlun": {"tolerance_bps": 5, "divergence_ratio": 0.8, "stop_buffer_bps": 10, "min_merged_bars_between_fractals": 1},
        "backtest": {},
    }


def test_daily_pipeline_runs_and_audits(tmp_path):
    bars = _make_1m_bars()
    inp = tmp_path / "in.parquet"
    bars.to_parquet(inp)
    out = tmp_path / "out"
    result = run_daily_pipeline(inp, out, "TSLA", 100000.0, _cfg())
    assert (out / "metrics.json").exists()
    assert (out / "trades.csv").exists()
    assert (out / "report.html").exists()
    assert result.trade_count >= 0


def test_daily_metrics_fields(tmp_path):
    bars = _make_1m_bars()
    inp = tmp_path / "in.parquet"
    bars.to_parquet(inp)
    out = tmp_path / "out"
    run_daily_pipeline(inp, out, "TSLA", 100000.0, _cfg())
    import json
    m = json.loads((out / "metrics.json").read_text())
    for k in ("total_return", "sharpe", "max_drawdown", "trade_count", "win_rate"):
        assert k in m
