from __future__ import annotations

import numpy as np
import pandas as pd

from chanback.backtest.engine import run_backtest
from chanback.backtest.metrics import compute_metrics
from chanback.strategy.chanlun_strategy import Signal, make_signal

NY = "America/New_York"


def _legal_entry_ts(bars: pd.DataFrame, no_new_after_min: int | None) -> np.ndarray:
    if no_new_after_min is None:
        return bars["ts"].to_numpy()
    ts_et = pd.to_datetime(bars["ts"], utc=True).dt.tz_convert(NY)
    minutes = ts_et.dt.hour * 60 + ts_et.dt.minute
    return bars.loc[minutes < no_new_after_min, "ts"].to_numpy()


def _fixed_holding_exits(entries: list[Signal], bars: pd.DataFrame, holding_minutes: int) -> list[Signal]:
    ts_idx = pd.DatetimeIndex(pd.to_datetime(bars["ts"], utc=True)).sort_values()
    exits: list[Signal] = []
    for entry in entries:
        target = pd.Timestamp(entry.ts) + pd.Timedelta(minutes=holding_minutes)
        idx = ts_idx.searchsorted(target, side="left")  # pd searchsorted 支持 tz-aware；np.datetime64 会丢 tz 导致比较失败
        if idx < len(ts_idx):
            exits.append(make_signal("divergence_exit", pd.Timestamp(ts_idx[idx]), 0, 0, "monkey_time_exit", (), "monkey"))
    return exits


def generate_monkey_signals(real_entries: list[Signal], bars: pd.DataFrame, rng: np.random.Generator, no_new_after_min: int | None = None, stop_bps: int = 50) -> list[Signal]:
    n = len(real_entries)
    if n == 0:
        return []
    legal = _legal_entry_ts(bars, no_new_after_min)
    if len(legal) < n:
        raise ValueError(f"legal bars ({len(legal)}) < signals ({n})")
    chosen = rng.choice(legal, size=n, replace=False)
    lookup = bars.copy()
    lookup["ts"] = pd.to_datetime(lookup["ts"], utc=True)
    lookup = lookup.set_index("ts")
    out: list[Signal] = []
    for ts in chosen:
        ts = pd.Timestamp(ts)
        bar = lookup.loc[ts]
        stop = float(bar["low"]) * (1 - stop_bps / 10000)
        out.append(make_signal("third_buy", ts, 0.0, stop, "monkey", (), "monkey"))
    return out


def _percentile_rank(value: float, distribution: list[float]) -> float:
    arr = np.asarray(distribution, dtype=float)
    return float(np.mean(arr < value))


def _run(bars: pd.DataFrame, entries: list[Signal], exits: list[Signal], config: dict):
    init = config["portfolio"]["initial_cash"]
    res = run_backtest(
        bars,
        entries,
        exits,
        init,
        config["portfolio"]["risk_per_trade"],
        config["chanlun"].get("stop_buffer_bps", 0),
        config["costs"].get("slippage_bps", 0),
        config["costs"].get("commission_per_share", 0),
        config["costs"].get("minimum_commission", 0),
        config["chanlun"].get("max_holding_days", 3),
        config["costs"].get("gap_slip_bps", 5),
        config.get("backtest", {}).get("no_new_after_min"),
        config.get("backtest", {}).get("force_flat_min"),
    )
    return res, compute_metrics(res, bars, init)


def permutation_test(bars: pd.DataFrame, real_entries: list[Signal], real_exits: list[Signal], config: dict, n_permutations: int = 1000, seed: int = 42) -> dict:
    rng = np.random.default_rng(seed)
    real_res, real_metrics = _run(bars, real_entries, real_exits, config)
    holding = int(np.median([t.holding_minutes for t in real_res.trades] or [30]))
    sharpes: list[float] = []
    returns: list[float] = []
    pfs: list[float] = []
    for _ in range(n_permutations):
        entries = generate_monkey_signals(real_entries, bars, rng)
        exits = _fixed_holding_exits(entries, bars, holding)
        _, metrics = _run(bars, entries, exits, config)
        sharpes.append(metrics["sharpe"])
        returns.append(metrics["total_return"])
        pfs.append(metrics["profit_factor"])
    return {
        "real_sharpe": real_metrics["sharpe"],
        "real_return": real_metrics["total_return"],
        "real_profit_factor": real_metrics["profit_factor"],
        "monkey_sharpe_mean": float(np.mean(sharpes)) if sharpes else 0.0,
        "monkey_sharpe_p95": float(np.percentile(sharpes, 95)) if sharpes else 0.0,
        "sharpe_percentile_rank": _percentile_rank(real_metrics["sharpe"], sharpes),
        "return_percentile_rank": _percentile_rank(real_metrics["total_return"], returns),
        "profit_factor_percentile_rank": _percentile_rank(real_metrics["profit_factor"], pfs),
        "significant_sharpe_at_5pct": _percentile_rank(real_metrics["sharpe"], sharpes) >= 0.95,
        "n_permutations": n_permutations,
        "seed": seed,
    }
