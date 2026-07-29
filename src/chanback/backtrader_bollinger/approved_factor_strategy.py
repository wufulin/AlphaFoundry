from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import backtrader as bt
import numpy as np
import pandas as pd

from chanback.backtrader_bollinger.approved_factors import (
    REGISTERED_CANDIDATE_IDS,
    evaluate_candidate_policy,
)
from chanback.backtrader_bollinger.metrics import compute_strategy_metrics
from chanback.backtrader_bollinger.strategy import BollingerBandwidthStrategy


@dataclass(frozen=True)
class ApprovedFactorRunResult:
    trades: list[dict[str, Any]]
    signals: list[dict[str, Any]]
    equity_curve: pd.DataFrame
    metrics: dict[str, Any]


class ApprovedFactorCommissionInfo(bt.CommInfoBase):
    params = (
        ("commission", 0.0),
        ("minimum", 0.0),
        ("stocklike", True),
        ("commtype", bt.CommInfoBase.COMM_FIXED),
    )

    def _getcommission(self, size, price, pseudoexec):
        if size == 0:
            return 0.0
        raw = abs(size) * float(self.p.commission)
        return max(raw, float(self.p.minimum))


FACTOR_COLUMNS = (
    "volatility_short",
    "volatility_reference",
    "volatility_size_multiplier",
    "volatility_ready",
    "momentum_return_short",
    "momentum_return_long",
    "momentum_direction",
    "momentum_ready",
    "drawdown_from_peak",
    "drawdown_long_allowed",
    "drawdown_ready",
    "all_factors_ready",
)


class ApprovedFactorData(bt.feeds.PandasData):
    lines = FACTOR_COLUMNS
    params = tuple((column, -1) for column in FACTOR_COLUMNS)


class ApprovedFactorDevelopmentStrategy(BollingerBandwidthStrategy):
    params = dict(
        candidate_id="baseline",
        trade_start="2015-01-01",
    )

    def __init__(self):
        super().__init__()
        if self.p.candidate_id not in REGISTERED_CANDIDATE_IDS:
            raise ValueError(
                f"unknown approved factor candidate: {self.p.candidate_id}"
            )
        start = pd.Timestamp(str(self.p.trade_start))
        if start.tzinfo is not None:
            start = start.tz_convert("UTC").tz_localize(None)
        self._trade_start = start.to_pydatetime()
        self.factor_decisions: list[dict[str, Any]] = []

    def _enter_long(
        self,
        ts: str,
        close: float,
        bandwidth: float,
    ) -> None:
        self._enter_approved_side("long", ts, close, bandwidth)

    def _enter_short_or_reject(
        self,
        ts: str,
        close: float,
        bandwidth: float,
    ) -> None:
        if not self._development_started():
            return
        if not bool(self.p.allow_short):
            self._record_signal(
                ts,
                "short_rejected",
                close,
                bandwidth,
                "lower band breakout with short disabled",
            )
            return
        self._enter_approved_side("short", ts, close, bandwidth)

    def _enter_approved_side(
        self,
        side: str,
        ts: str,
        close: float,
        bandwidth: float,
    ) -> None:
        if not self._development_started():
            return
        decision = evaluate_candidate_policy(
            self._factor_row(),
            str(self.p.candidate_id),
            side,
        )
        decision_row = {
            "ts": ts,
            **decision.to_dict(),
        }
        self.factor_decisions.append(decision_row)
        if not decision.entry_allowed:
            self._record_signal(
                ts,
                "factor_rejected",
                close,
                bandwidth,
                (
                    f"{decision.candidate_id}:{decision.reason_code}:"
                    f"{side}"
                ),
            )
            return

        raw_size = self._position_size(close)
        size = int(
            np.floor(raw_size * float(decision.position_size_multiplier))
        )
        if size < int(self.p.min_trade_shares):
            return
        signal_type = "long_entry" if side == "long" else "short_entry"
        band = "upper" if side == "long" else "lower"
        self._record_signal(
            ts,
            signal_type,
            close,
            bandwidth,
            (
                f"{band} band breakout; candidate={decision.candidate_id}; "
                f"policy={decision.reason_code}; "
                f"size_multiplier={decision.position_size_multiplier:.6f}"
            ),
        )
        self.order = (
            self.buy(size=size) if side == "long" else self.sell(size=size)
        )
        self.order.addinfo(
            signal_type=signal_type,
            candidate_id=decision.candidate_id,
        )

    def notify_order(self, order):
        completed_entry = (
            order.status == order.Completed
            and order.info.get("signal_type", "")
            in {"long_entry", "short_entry"}
        )
        super().notify_order(order)
        if completed_entry and self.trades:
            self.trades[-1]["candidate_id"] = str(self.p.candidate_id)

    def _append_equity(self, ts: str) -> None:
        if self._development_started():
            super()._append_equity(ts)

    def _development_started(self) -> bool:
        current = self.data.datetime.datetime(0)
        return current >= self._trade_start

    def _factor_row(self) -> dict[str, Any]:
        return {
            column: float(getattr(self.data, column)[0])
            for column in FACTOR_COLUMNS
        }


def run_approved_factor_backtest(
    history_bars: pd.DataFrame,
    factor_frame: pd.DataFrame,
    candidate_id: str,
    trade_start: str,
    params: dict[str, Any],
    initial_cash: float,
    commission_per_share: float,
    minimum_commission: float,
    slippage_bps: int,
) -> ApprovedFactorRunResult:
    if candidate_id not in REGISTERED_CANDIDATE_IDS:
        raise ValueError(f"unknown approved factor candidate: {candidate_id}")
    feed_frame = _build_feed_frame(history_bars, factor_frame)
    trade_start_ts = pd.Timestamp(trade_start, tz="UTC")
    eligible = feed_frame.loc[
        feed_frame["all_factors_ready"].astype(bool),
        "ts",
    ]
    if eligible.empty:
        raise ValueError("approved factors never become commonly eligible")
    common_eligibility_start = pd.Timestamp(eligible.iloc[0])
    metric_start_ts = max(trade_start_ts, common_eligibility_start)
    metric_bars = feed_frame.loc[
        feed_frame["ts"] >= metric_start_ts,
        ["symbol", "ts", "open", "high", "low", "close", "volume"],
    ].reset_index(drop=True)
    if metric_bars.empty:
        raise ValueError("approved factor evaluation split is empty")

    cerebro = bt.Cerebro(stdstats=False)
    cerebro.broker.setcash(float(initial_cash))
    if slippage_bps:
        cerebro.broker.set_slippage_perc(float(slippage_bps) / 10000)
    if commission_per_share or minimum_commission:
        cerebro.broker.addcommissioninfo(
            ApprovedFactorCommissionInfo(
                commission=float(commission_per_share),
                minimum=float(minimum_commission),
            )
        )
    cerebro.adddata(_approved_factor_feed(feed_frame))
    cerebro.addstrategy(
        ApprovedFactorDevelopmentStrategy,
        candidate_id=candidate_id,
        trade_start=trade_start,
        **params,
    )
    strategy = cerebro.run()[0]
    equity = pd.DataFrame(strategy.equity)
    if not equity.empty:
        equity_timestamps = pd.to_datetime(equity["ts"], utc=True)
        equity = equity.loc[
            equity_timestamps >= metric_start_ts
        ].reset_index(drop=True)
    equity_series = (
        pd.Series(
            equity["equity"].to_numpy(),
            index=pd.to_datetime(equity["ts"], utc=True),
        )
        if not equity.empty
        else pd.Series(dtype=float)
    )
    trades = list(strategy.trades)
    commission_paid = float(
        sum(
            float(trade.get("entry_commission", 0.0))
            + float(trade.get("exit_commission", 0.0))
            for trade in trades
        )
    )
    metrics = compute_strategy_metrics(
        equity_series,
        trades,
        metric_bars,
        initial_cash,
        commission_paid,
        0.0,
    )
    metrics.update(
        {
            "initial_cash": float(initial_cash),
            "ending_equity": float(cerebro.broker.getvalue()),
        }
    )
    return ApprovedFactorRunResult(
        trades=trades,
        signals=_filter_rows_from(
            list(strategy.signals),
            metric_start_ts,
        ),
        equity_curve=equity,
        metrics=metrics,
    )


def _build_feed_frame(
    bars: pd.DataFrame,
    factor_frame: pd.DataFrame,
) -> pd.DataFrame:
    required = {"symbol", "ts", "open", "high", "low", "close", "volume"}
    missing = sorted(required - set(bars.columns))
    if missing:
        raise ValueError(
            f"approved factor bars require columns: {', '.join(missing)}"
        )
    missing_factors = sorted({"ts", *FACTOR_COLUMNS} - set(factor_frame.columns))
    if missing_factors:
        raise ValueError(
            "approved factor frame is missing columns: "
            + ", ".join(missing_factors)
        )
    work = bars.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True, errors="raise")
    factors = factor_frame.copy()
    factors["ts"] = pd.to_datetime(factors["ts"], utc=True, errors="raise")
    merged = work.merge(
        factors[["ts", *FACTOR_COLUMNS]],
        on="ts",
        how="left",
        validate="one_to_one",
    )
    if merged[list(FACTOR_COLUMNS)].isna().all(axis=1).any():
        raise ValueError("approved factor frame does not cover every history bar")
    return merged.sort_values("ts", kind="stable").reset_index(drop=True)


def _approved_factor_feed(frame: pd.DataFrame) -> ApprovedFactorData:
    work = frame.copy()
    work["ts"] = (
        pd.to_datetime(work["ts"], utc=True)
        .dt.tz_localize(None)
    )
    work = work.sort_values("ts", kind="stable").set_index("ts")
    return ApprovedFactorData(
        dataname=work,
        open="open",
        high="high",
        low="low",
        close="close",
        volume="volume",
        openinterest=None,
    )


def _filter_rows_from(
    rows: list[dict[str, Any]],
    start: pd.Timestamp,
) -> list[dict[str, Any]]:
    return [
        row
        for row in rows
        if pd.Timestamp(str(row["ts"])).tz_localize("UTC") >= start
    ]
