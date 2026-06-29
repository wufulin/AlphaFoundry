from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

import backtrader as bt
import numpy as np


@dataclass(frozen=True)
class SignalRecord:
    ts: str
    signal_type: str
    close: float
    bandwidth: float
    volume: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "ts": self.ts,
            "signal_type": self.signal_type,
            "close": self.close,
            "bandwidth": self.bandwidth,
            "volume": self.volume,
            "reason": self.reason,
        }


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

    def __init__(self):
        self.bbands = bt.ind.BollingerBands(
            self.data.close,
            period=self.p.bb_period,
            devfactor=self.p.bb_devfactor,
        )
        self.atr = bt.ind.ATR(self.data, period=self.p.atr_period)
        self.volume_sma = bt.ind.SMA(self.data.volume, period=self.p.volume_sma_period)
        self.order = None
        self.bandwidth_history: list[float] = []
        self.signals: list[dict[str, Any]] = []
        self.trades: list[dict[str, Any]] = []
        self.equity: list[dict[str, Any]] = []
        self.entry_bar: int | None = None
        self.squeeze_armed = False

    def next(self):
        ts = self.data.datetime.datetime(0).isoformat()
        close = float(self.data.close[0])
        top = float(self.bbands.top[0])
        mid = float(self.bbands.mid[0])
        bot = float(self.bbands.bot[0])
        bandwidth = (top - bot) / mid if mid else 0.0

        if self.order is not None:
            self._append_equity(ts)
            self._append_bandwidth(bandwidth)
            return

        if self._was_compressed():
            self.squeeze_armed = True

        if self.position:
            self._maybe_exit(ts, close, mid)
        else:
            long_breakout = close > top * (1 + self.p.breakout_buffer_bps / 10000)
            short_breakout = close < bot * (1 - self.p.breakout_buffer_bps / 10000)
            if self.squeeze_armed and (long_breakout or short_breakout):
                if self._volume_confirmed():
                    if long_breakout:
                        self._enter_long(ts, close, bandwidth)
                    else:
                        self._enter_short_or_reject(ts, close, bandwidth)
                    self.squeeze_armed = False
                else:
                    self._record_signal(ts, "volume_rejected", close, bandwidth, "breakout without volume confirmation")
                    self.squeeze_armed = False

        self._append_equity(ts)
        self._append_bandwidth(bandwidth)

    def notify_order(self, order):
        if order.status in {order.Submitted, order.Accepted}:
            return
        if order.status == order.Completed:
            signal_type = order.info.get("signal_type", "")
            if signal_type in {"long_entry", "short_entry"}:
                self.entry_bar = len(self)
                self.trades.append(
                    {
                        "side": "long" if signal_type == "long_entry" else "short",
                        "entry_ts": self.data.datetime.datetime(0).isoformat(),
                        "entry_price": float(order.executed.price),
                        "exit_ts": "",
                        "exit_price": 0.0,
                        "size": int(abs(order.executed.size)),
                        "pnl": 0.0,
                        "gross_value": float(abs(order.executed.value)),
                        "holding_days": 0,
                        "exit_reason": "",
                    }
                )
            elif signal_type.endswith("_exit") and self.trades:
                self._mark_exit(float(order.executed.price), signal_type)
        self.order = None

    def stop(self):
        if self.position and self.trades and not self.trades[-1]["exit_reason"]:
            self._mark_exit(float(self.data.close[0]), "end")

    def _was_compressed(self) -> bool:
        lookback = int(self.p.bandwidth_lookback)
        if len(self.bandwidth_history) < lookback:
            return False
        window = self.bandwidth_history[-lookback:]
        threshold = float(np.quantile(window, float(self.p.bandwidth_quantile)))
        return self.bandwidth_history[-1] <= threshold

    def _volume_confirmed(self) -> bool:
        volume = float(self.data.volume[0])
        baseline = float(self.volume_sma[0])
        if not np.isfinite(baseline) or baseline <= 0:
            return False
        return volume >= baseline * float(self.p.volume_multiplier)

    def _enter_long(self, ts: str, close: float, bandwidth: float) -> None:
        size = self._position_size(close)
        if size < int(self.p.min_trade_shares):
            return
        self._record_signal(ts, "long_entry", close, bandwidth, "upper band close breakout after squeeze")
        self.order = self.buy(size=size)
        self.order.addinfo(signal_type="long_entry")

    def _enter_short_or_reject(self, ts: str, close: float, bandwidth: float) -> None:
        if not bool(self.p.allow_short):
            self._record_signal(ts, "short_rejected", close, bandwidth, "lower band breakout with short disabled")
            return
        size = self._position_size(close)
        if size < int(self.p.min_trade_shares):
            return
        self._record_signal(ts, "short_entry", close, bandwidth, "lower band close breakout after squeeze")
        self.order = self.sell(size=size)
        self.order.addinfo(signal_type="short_entry")

    def _maybe_exit(self, ts: str, close: float, mid: float) -> None:
        if self.position.size > 0 and close < mid:
            self._record_signal(ts, "long_exit", close, 0.0, "close fell below middle band")
            self.order = self.close()
            self.order.addinfo(signal_type="long_exit")
            return
        if self.position.size < 0 and close > mid:
            self._record_signal(ts, "short_exit", close, 0.0, "close rose above middle band")
            self.order = self.close()
            self.order.addinfo(signal_type="short_exit")
            return
        if self.entry_bar is not None and len(self) - self.entry_bar >= int(self.p.max_holding_days):
            exit_type = "long_exit" if self.position.size > 0 else "short_exit"
            self._record_signal(ts, exit_type, close, 0.0, "max holding days")
            self.order = self.close()
            self.order.addinfo(signal_type=exit_type)

    def _position_size(self, close: float) -> int:
        budget = self.broker.getvalue() * float(self.p.max_position_pct)
        return int(budget // close) if close > 0 else 0

    def _record_signal(self, ts: str, signal_type: str, close: float, bandwidth: float, reason: str) -> None:
        self.signals.append(
            SignalRecord(
                ts=ts,
                signal_type=signal_type,
                close=float(close),
                bandwidth=float(bandwidth),
                volume=float(self.data.volume[0]),
                reason=reason,
            ).to_dict()
        )

    def _append_bandwidth(self, bandwidth: float) -> None:
        if np.isfinite(bandwidth) and bandwidth > 0:
            self.bandwidth_history.append(float(bandwidth))

    def _append_equity(self, ts: str) -> None:
        self.equity.append({"ts": ts, "equity": float(self.broker.getvalue())})

    def _mark_exit(self, exit_price: float, reason: str) -> None:
        trade = self.trades[-1]
        exit_ts = self.data.datetime.datetime(0).isoformat()
        entry_price = float(trade["entry_price"])
        size = int(trade["size"])
        if trade["side"] == "short":
            pnl = (entry_price - exit_price) * size
        else:
            pnl = (exit_price - entry_price) * size
        exit_dt = self.data.datetime.datetime(0)
        entry_dt = datetime.fromisoformat(str(trade["entry_ts"]))
        holding_days = (exit_dt - entry_dt).days
        trade["exit_ts"] = exit_ts
        trade["exit_price"] = float(exit_price)
        trade["exit_reason"] = reason
        trade["pnl"] = float(pnl)
        trade["holding_days"] = max(int(holding_days), 0)
