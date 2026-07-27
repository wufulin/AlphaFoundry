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
        volume_confirmation="relative",
        volume_zscore_threshold=0.0,
        trend_filter="off",
        trend_period=120,
        trend_slope_lookback=20,
    )

    def __init__(self):
        self._validate_factor_params()
        self.bbands = bt.ind.BollingerBands(
            self.data.close,
            period=self.p.bb_period,
            devfactor=self.p.bb_devfactor,
        )
        self.atr = bt.ind.ATR(self.data, period=self.p.atr_period)
        self.volume_sma = bt.ind.SMA(self.data.volume, period=self.p.volume_sma_period)
        self.order = None
        self.bandwidth_history: list[float] = []
        self.volume_history: list[float] = []
        self.close_history: list[float] = []
        self.signals: list[dict[str, Any]] = []
        self.trades: list[dict[str, Any]] = []
        self.equity: list[dict[str, Any]] = []
        self.entry_bar: int | None = None
        self.squeeze_armed = False
        self.initial_stop: float | None = None
        self.trailing_stop: float | None = None
        self.take_profit: float | None = None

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
            self._append_volume()
            self._append_close(close)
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
                    side = "long" if long_breakout else "short"
                    trend_allowed, trend_reason = self._trend_confirmed(side, close)
                    if not trend_allowed:
                        self._record_signal(ts, "trend_rejected", close, bandwidth, trend_reason)
                    elif long_breakout:
                        self._enter_long(ts, close, bandwidth)
                    else:
                        self._enter_short_or_reject(ts, close, bandwidth)
                    self.squeeze_armed = False
                else:
                    self._record_signal(ts, "volume_rejected", close, bandwidth, "breakout without volume confirmation")
                    self.squeeze_armed = False

        self._append_equity(ts)
        self._append_bandwidth(bandwidth)
        self._append_volume()
        self._append_close(close)

    def notify_order(self, order):
        if order.status in {order.Submitted, order.Accepted}:
            return
        if order.status == order.Completed:
            signal_type = order.info.get("signal_type", "")
            if signal_type in {"long_entry", "short_entry"}:
                self.entry_bar = len(self)
                self._set_risk_levels(signal_type, float(order.executed.price))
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
                        "entry_commission": float(order.executed.comm),
                        "exit_commission": 0.0,
                        "holding_days": 0,
                        "exit_reason": "",
                    }
                )
            elif signal_type and signal_type not in {"long_entry", "short_entry"} and self.trades:
                self._mark_exit(float(order.executed.price), signal_type, float(order.executed.comm))
                self._clear_risk_levels()
        self.order = None

    def stop(self):
        if self.position and self.trades and not self.trades[-1]["exit_reason"]:
            self._mark_exit(float(self.data.close[0]), "end", 0.0)

    def _was_compressed(self) -> bool:
        lookback = int(self.p.bandwidth_lookback)
        if len(self.bandwidth_history) < lookback:
            return False
        window = self.bandwidth_history[-lookback:]
        threshold = float(np.quantile(window, float(self.p.bandwidth_quantile)))
        return self.bandwidth_history[-1] <= threshold

    def _volume_confirmed(self) -> bool:
        mode = str(self.p.volume_confirmation)
        if mode == "off":
            return True
        lookback = int(self.p.volume_sma_period)
        if mode == "zscore":
            if len(self.volume_history) < lookback:
                return False
            values = self._winsorized_volumes(self.volume_history[-lookback:])
            baseline = float(np.mean(values))
            dispersion = float(np.std(values))
            if not np.isfinite(baseline) or not np.isfinite(dispersion):
                return False
            if dispersion <= 0:
                return float(self.data.volume[0]) > baseline
            zscore = (float(self.data.volume[0]) - baseline) / dispersion
            return zscore >= float(self.p.volume_zscore_threshold)
        if len(self.volume_history) < lookback - 1:
            return False
        raw_values = [*self.volume_history[-(lookback - 1) :], float(self.data.volume[0])]
        values = self._winsorized_volumes(raw_values)
        volume = float(values[-1])
        baseline = float(np.mean(values))
        if not np.isfinite(baseline) or baseline <= 0:
            return False
        return volume >= baseline * float(self.p.volume_multiplier)

    def _trend_confirmed(self, side: str, close: float) -> tuple[bool, str]:
        mode = str(self.p.trend_filter)
        if mode == "off" or (mode == "short_sma" and side == "long"):
            return True, ""

        period = int(self.p.trend_period)
        slope_lookback = int(self.p.trend_slope_lookback)
        values = [*self.close_history, close]
        required = period + slope_lookback
        if len(values) < required:
            return False, f"{mode} unavailable before {required} closes"
        current_sma = float(np.mean(values[-period:]))
        previous_sma = float(np.mean(values[-period - slope_lookback : -slope_lookback]))
        if side == "long":
            allowed = close > current_sma and current_sma > previous_sma
        else:
            allowed = close < current_sma and current_sma < previous_sma
        reason = (
            f"{mode} confirmed {side}"
            if allowed
            else f"{mode} rejected {side}: price and slow SMA slope disagree"
        )
        return allowed, reason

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
        if self.position.size > 0:
            self._update_long_trailing_stop(close)
            if self.initial_stop is not None and close <= self.initial_stop:
                self._submit_exit(ts, "long_stop", close, "close hit ATR initial stop")
                return
            if self.trailing_stop is not None and close <= self.trailing_stop:
                self._submit_exit(ts, "long_trailing_stop", close, "close hit ATR trailing stop")
                return
            if self.take_profit is not None and close >= self.take_profit:
                self._submit_exit(ts, "long_take_profit", close, "close hit ATR take profit")
                return
            if close < mid:
                self._submit_exit(ts, "long_exit", close, "close fell below middle band")
                return
        if self.position.size < 0:
            self._update_short_trailing_stop(close)
            if self.initial_stop is not None and close >= self.initial_stop:
                self._submit_exit(ts, "short_stop", close, "close hit ATR initial stop")
                return
            if self.trailing_stop is not None and close >= self.trailing_stop:
                self._submit_exit(ts, "short_trailing_stop", close, "close hit ATR trailing stop")
                return
            if self.take_profit is not None and close <= self.take_profit:
                self._submit_exit(ts, "short_take_profit", close, "close hit ATR take profit")
                return
            if close > mid:
                self._submit_exit(ts, "short_exit", close, "close rose above middle band")
                return
        if self.entry_bar is not None and len(self) - self.entry_bar >= int(self.p.max_holding_days):
            exit_type = "long_exit" if self.position.size > 0 else "short_exit"
            self._submit_exit(ts, exit_type, close, "max holding days")

    def _submit_exit(self, ts: str, signal_type: str, close: float, reason: str) -> None:
        self._record_signal(ts, signal_type, close, 0.0, reason)
        self.order = self.close()
        self.order.addinfo(signal_type=signal_type)

    def _set_risk_levels(self, signal_type: str, entry_price: float) -> None:
        atr = self._current_atr()
        stop_atr = float(self.p.stop_loss_atr or 0)
        trailing_atr = float(self.p.trailing_atr or 0)
        take_profit_atr = self.p.take_profit_atr
        if atr <= 0:
            return
        if signal_type == "long_entry":
            self.initial_stop = entry_price - atr * stop_atr if stop_atr > 0 else None
            self.trailing_stop = entry_price - atr * trailing_atr if trailing_atr > 0 else None
            self.take_profit = entry_price + atr * float(take_profit_atr) if take_profit_atr is not None else None
        else:
            self.initial_stop = entry_price + atr * stop_atr if stop_atr > 0 else None
            self.trailing_stop = entry_price + atr * trailing_atr if trailing_atr > 0 else None
            self.take_profit = entry_price - atr * float(take_profit_atr) if take_profit_atr is not None else None

    def _position_size(self, close: float) -> int:
        if close <= 0:
            return 0
        max_budget = self.broker.getvalue() * float(self.p.max_position_pct)
        max_size = int(max_budget // close)
        risk_per_share = self._current_atr() * float(self.p.stop_loss_atr or 0)
        if risk_per_share > 0:
            risk_budget = self.broker.getvalue() * float(self.p.risk_per_trade)
            risk_size = int(risk_budget // risk_per_share)
            return max(0, min(max_size, risk_size))
        return max_size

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

    def _append_volume(self) -> None:
        volume = float(self.data.volume[0])
        if np.isfinite(volume) and volume >= 0:
            self.volume_history.append(volume)

    def _append_close(self, close: float) -> None:
        if np.isfinite(close) and close > 0:
            self.close_history.append(float(close))

    def _winsorized_volumes(self, values: list[float]) -> list[float]:
        quantile = self.p.volume_winsorize_quantile
        if quantile is None:
            return values
        cap = float(np.quantile(values, float(quantile)))
        return [min(float(value), cap) for value in values]

    def _append_equity(self, ts: str) -> None:
        self.equity.append({"ts": ts, "equity": float(self.broker.getvalue())})

    def _mark_exit(self, exit_price: float, reason: str, exit_commission: float) -> None:
        trade = self.trades[-1]
        exit_ts = self.data.datetime.datetime(0).isoformat()
        entry_price = float(trade["entry_price"])
        size = int(trade["size"])
        if trade["side"] == "short":
            pnl = (entry_price - exit_price) * size
        else:
            pnl = (exit_price - entry_price) * size
        pnl -= float(trade.get("entry_commission", 0.0)) + float(exit_commission)
        exit_dt = self.data.datetime.datetime(0)
        entry_dt = datetime.fromisoformat(str(trade["entry_ts"]))
        holding_days = (exit_dt - entry_dt).days
        trade["exit_ts"] = exit_ts
        trade["exit_price"] = float(exit_price)
        trade["exit_reason"] = reason
        trade["pnl"] = float(pnl)
        trade["exit_commission"] = float(exit_commission)
        trade["holding_days"] = max(int(holding_days), 0)

    def _current_atr(self) -> float:
        value = float(self.atr[0])
        if not np.isfinite(value):
            return 0.0
        return max(value, 0.0)

    def _update_long_trailing_stop(self, close: float) -> None:
        atr = self._current_atr()
        trailing_atr = float(self.p.trailing_atr or 0)
        if atr <= 0 or trailing_atr <= 0:
            return
        candidate = close - atr * trailing_atr
        self.trailing_stop = candidate if self.trailing_stop is None else max(self.trailing_stop, candidate)

    def _update_short_trailing_stop(self, close: float) -> None:
        atr = self._current_atr()
        trailing_atr = float(self.p.trailing_atr or 0)
        if atr <= 0 or trailing_atr <= 0:
            return
        candidate = close + atr * trailing_atr
        self.trailing_stop = candidate if self.trailing_stop is None else min(self.trailing_stop, candidate)

    def _clear_risk_levels(self) -> None:
        self.initial_stop = None
        self.trailing_stop = None
        self.take_profit = None

    def _validate_factor_params(self) -> None:
        if str(self.p.volume_confirmation) not in {"relative", "zscore", "off"}:
            raise ValueError("volume_confirmation must be relative, zscore, or off")
        if str(self.p.trend_filter) not in {"off", "short_sma", "directional_sma"}:
            raise ValueError("trend_filter must be off, short_sma, or directional_sma")
        if float(self.p.volume_zscore_threshold) < 0:
            raise ValueError("volume_zscore_threshold must be non-negative")
        if int(self.p.trend_period) < 2 or int(self.p.trend_slope_lookback) < 1:
            raise ValueError("trend windows must be positive and trend_period must be at least 2")
