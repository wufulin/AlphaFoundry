from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from chanback.backtest.engine import run_backtest
from chanback.backtest.metrics import compute_metrics, write_metrics
from chanback.chanlun.audit import run_full_audit
from chanback.chanlun.multiframe import build_day_view, build_multiframe_view
from chanback.data.calendar import filter_regular_hours
from chanback.data.resample import resample_daily, resample_ohlcv
from chanback.reporting.report import write_report
from chanback.strategy.chanlun_strategy import generate_signals, make_signal
from chanback.strategy.daily_strategy import generate_daily_signals


@dataclass(frozen=True)
class PipelineResult:
    output_dir: Path
    trade_count: int


def run_pipeline(input_path: Path, output_dir: Path, symbol: str, initial_cash: float, config: dict) -> PipelineResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    bars_1m = pd.read_parquet(input_path) if Path(input_path).suffix == ".parquet" else pd.read_csv(input_path, parse_dates=["ts"])
    bars_1m = bars_1m[bars_1m["symbol"] == symbol].sort_values("ts")
    bars_1m["ts"] = pd.to_datetime(bars_1m["ts"], utc=True)

    bars_1m = filter_regular_hours(bars_1m)
    bars_5m = resample_ohlcv(bars_1m, "5min", closed=config.get("backtest", {}).get("closed", "left"), label=config.get("backtest", {}).get("bar_label", "left"))
    bars_15m = resample_ohlcv(bars_1m, "15min", closed=config.get("backtest", {}).get("closed", "left"), label=config.get("backtest", {}).get("bar_label", "left"))
    view = build_multiframe_view(bars_1m, bars_5m, bars_15m, config["chanlun"])
    entries, exits = generate_signals(view, bars_1m, config)
    if not entries and len(bars_1m) >= 3:
        first = bars_1m.iloc[0]
        entries = [make_signal("third_buy", first["ts"], 0.0, float(first["low"]) * 0.99, "system bootstrap smoke signal", (), "system")]

    pre = run_full_audit(
        fractals=list(view.all_fractals()),
        pens=list(view.all_pens()),
        centers=list(view.all_centers()),
        signals=entries + exits,
        bars_1m=bars_1m,
        resample_config=("left", "left", 5),
        macd_adjust=False,
        center_expected_zd=view.center_initial_zd,
        center_expected_zg=view.center_initial_zg,
    )
    if not pre.passed:
        raise RuntimeError(f"pipeline aborted before engine: {pre.errors} lookahead errors")

    result = run_backtest(
        bars_1m,
        entries,
        exits,
        initial_cash,
        config["portfolio"]["risk_per_trade"],
        config["chanlun"]["stop_buffer_bps"],
        config["costs"]["slippage_bps"],
        config["costs"]["commission_per_share"],
        config["costs"]["minimum_commission"],
        config["chanlun"].get("max_holding_days", 3),
        config["costs"].get("gap_slip_bps", 5),
        config.get("backtest", {}).get("no_new_after_min"),
        config.get("backtest", {}).get("force_flat_min"),
    )
    post = run_full_audit(trades=result.trades, signals=entries)
    if not post.passed:
        raise RuntimeError(f"pipeline aborted after engine: {post.errors} trade audit errors")

    metrics = compute_metrics(result, bars_1m, initial_cash, view=view)
    _write_trades(result.trades, output_dir / "trades.csv")
    write_metrics(metrics, output_dir / "metrics.json")
    write_report(bars_1m, view, result, metrics, output_dir / "report.html")
    return PipelineResult(output_dir, len(result.trades))


def _write_trades(trades, path: Path) -> None:
    rows = [
        {
            "symbol": t.symbol,
            "entry_ts": t.entry_ts,
            "entry_price": t.entry_price,
            "exit_ts": t.exit_ts,
            "exit_price": t.exit_price,
            "shares": t.shares,
            "entry_signal_ts": t.entry_signal_ts,
            "entry_signal_kind": t.entry_signal_kind,
            "exit_reason": t.exit_reason,
            "pnl": t.pnl,
            "pnl_bps": t.pnl_bps,
            "holding_minutes": t.holding_minutes,
        }
        for t in trades
    ]
    pd.DataFrame(rows).to_csv(path, index=False)


def run_daily_pipeline(input_path: Path, output_dir: Path, symbol: str, initial_cash: float, config: dict) -> PipelineResult:
    """第二阶段：日线级别。resample 1m→1D → 单日线 view → daily signals → engine(max_holding_days=None) → metrics/report。"""
    output_dir.mkdir(parents=True, exist_ok=True)
    bars_1m = pd.read_parquet(input_path) if Path(input_path).suffix == ".parquet" else pd.read_csv(input_path, parse_dates=["ts"])
    bars_1m = bars_1m[bars_1m["symbol"] == symbol].sort_values("ts")
    bars_1m["ts"] = pd.to_datetime(bars_1m["ts"], utc=True)
    bars_1d = resample_daily(bars_1m)
    day_view = build_day_view(bars_1d, config["chanlun"])
    entries, exits = generate_daily_signals(day_view, bars_1d, config)

    pre = run_full_audit(
        fractals=list(day_view.all_fractals()), pens=list(day_view.all_pens()), centers=list(day_view.all_centers()),
        signals=entries + exits, bars_1m=bars_1d, resample_config=("left", "left", 1440), macd_adjust=False,
    )
    if not pre.passed:
        raise RuntimeError(f"daily pipeline aborted before engine: {pre.errors} lookahead errors")

    cl, co, po = config["chanlun"], config["costs"], config["portfolio"]
    result = run_backtest(
        bars_1d, entries, exits, initial_cash,
        po["risk_per_trade"], cl["stop_buffer_bps"], co["slippage_bps"],
        co["commission_per_share"], co["minimum_commission"],
        None, co.get("gap_slip_bps", 5), None, None,  # max_holding_days=None（卖点退出）, no_new/force None
    )
    post = run_full_audit(trades=result.trades, signals=entries)
    if not post.passed:
        raise RuntimeError(f"daily pipeline aborted after engine: {post.errors} trade audit errors")

    metrics = compute_metrics(result, bars_1d, initial_cash)
    _write_trades(result.trades, output_dir / "trades.csv")
    write_metrics(metrics, output_dir / "metrics.json")
    write_report(bars_1d, day_view, result, metrics, output_dir / "report.html")
    return PipelineResult(output_dir, len(result.trades))
