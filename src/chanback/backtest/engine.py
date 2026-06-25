from __future__ import annotations

import pandas as pd

from chanback.backtest.orders import BacktestResult, Position, Trade

NY = "America/New_York"


def _et(ts: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(ts)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    return ts.tz_convert(NY)


def _minutes_since_midnight(ts: pd.Timestamp) -> int:
    et = _et(ts)
    return et.hour * 60 + et.minute


def _trading_date(ts: pd.Timestamp) -> str:
    return _et(ts).date().isoformat()


def run_backtest(
    bars: pd.DataFrame,
    entry_signals: list,
    exit_signals: list,
    initial_cash: float,
    risk_per_trade: float,
    stop_buffer_bps: int,
    slippage_bps: int,
    commission_per_share: float,
    minimum_commission: float,
    max_holding_days: int | None = 3,
    gap_slip_bps: int = 5,
    no_new_after_min: int | None = None,
    force_flat_min: int | None = None,
) -> BacktestResult:
    work = bars.sort_values("ts").reset_index(drop=True).copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    entry_by_ts = {pd.Timestamp(s.ts): s for s in entry_signals}
    exit_by_ts = {pd.Timestamp(s.ts): s for s in exit_signals}

    trading_dates = sorted({_trading_date(ts) for ts in work["ts"]})
    td_ordinal = {d: i for i, d in enumerate(trading_dates)}
    gap_factor = 1 - gap_slip_bps / 10000

    cash = float(initial_cash)
    position: Position | None = None
    pending_entry: tuple[Position, float, float, float] | None = None
    trades: list[Trade] = []
    equity_vals: list[float] = []
    cash_vals: list[float] = []
    index_ts: list[pd.Timestamp] = []
    commission_paid = 0.0
    slippage_paid = 0.0
    skipped = 0

    def commission(shares: float) -> float:
        return max(float(shares) * commission_per_share, minimum_commission)

    for i in range(len(work)):
        bar = work.iloc[i]
        ts = pd.Timestamp(bar["ts"])
        minute = _minutes_since_midnight(ts)
        prev_ts = pd.Timestamp(work.iloc[i - 1]["ts"]) if i > 0 else None
        is_new_trading_day = prev_ts is not None and _trading_date(prev_ts) != _trading_date(ts)

        if pending_entry is not None and pending_entry[0].entry_ts <= ts:
            position, cash_debit, comm, slip = pending_entry
            cash -= cash_debit
            commission_paid += comm
            slippage_paid += slip
            pending_entry = None

        if position is not None and ts > position.entry_ts:
            exit_ts = None
            exit_price = None
            reason = None
            bar_open = float(bar["open"])
            bar_low = float(bar["low"])
            bar_close = float(bar["close"])

            def trigger_fill(trigger: float) -> float:
                base = min(float(trigger), bar_open)
                if is_new_trading_day and bar_open < trigger:
                    return base * gap_factor
                return base

            if bar_low <= position.stop_level:
                exit_price = trigger_fill(position.stop_level)
                exit_ts = ts
                reason = "stop_loss"
            elif position.structure_exit_level is not None and position.structure_exit_level > 0 and bar_low < position.structure_exit_level:
                exit_price = trigger_fill(position.structure_exit_level)
                exit_ts = ts
                reason = "structure_exit"
            elif ts in exit_by_ts:
                exit_price = bar_close
                exit_ts = ts
                reason = "divergence_exit" if exit_by_ts[ts].kind == "divergence_exit" else "structure_exit"
            elif max_holding_days is not None and td_ordinal[_trading_date(ts)] - td_ordinal[position.entry_trading_date] >= max_holding_days:
                exit_price = bar_close
                exit_ts = ts
                reason = "time_flat"
            elif force_flat_min is not None and minute >= force_flat_min:
                exit_price = bar_close
                exit_ts = ts
                reason = "time_flat"

            if exit_ts is not None and exit_price is not None and reason is not None:
                gross = exit_price * position.shares
                comm = commission(position.shares)
                proceeds = gross - comm
                cost = position.entry_price * position.shares
                pnl = proceeds - cost - position.entry_commission
                trades.append(
                    Trade(
                        position.symbol,
                        position.entry_ts,
                        position.entry_price,
                        exit_ts,
                        float(exit_price),
                        position.shares,
                        reason,
                        position.entry_signal_ts,
                        position.entry_signal_kind,
                        float(pnl),
                        float(pnl / cost * 10000 if cost > 0 else 0.0),
                        int((exit_ts - position.entry_ts).total_seconds() // 60),
                    )
                )
                cash += proceeds
                commission_paid += comm
                position = None

        if position is None and pending_entry is None and i + 1 < len(work):
            sig = entry_by_ts.get(ts)
            time_ok = no_new_after_min is None or minute < no_new_after_min
            if sig is not None and time_ok:
                next_bar = work.iloc[i + 1]
                raw_open = float(next_bar["open"])
                fill = round(raw_open * (1 + slippage_bps / 10000), 6)
                stop = float(sig.stop_level) * (1 - stop_buffer_bps / 10000)
                if stop >= fill:
                    skipped += 1
                else:
                    risk_per_share = fill - stop
                    risk_budget = cash * risk_per_trade
                    shares = int(risk_budget // risk_per_share)
                    max_by_cash = int((cash - minimum_commission) // fill)
                    shares = max(0, min(shares, max_by_cash))
                    if shares >= 1:
                        comm = commission(shares)
                        slip = (fill - raw_open) * shares
                        pending_entry = (
                            Position(
                                str(next_bar["symbol"]),
                                pd.Timestamp(next_bar["ts"]),
                                fill,
                                shares,
                                stop,
                                float(sig.price_level),
                                comm,
                                pd.Timestamp(sig.ts),
                                sig.kind,
                                sig.reason,
                                _trading_date(pd.Timestamp(next_bar["ts"])),
                            ),
                            fill * shares + comm,
                            comm,
                            slip,
                        )
                    else:
                        skipped += 1

        mtm = position.shares * float(bar["close"]) if position is not None else 0.0
        equity_vals.append(cash + mtm)
        cash_vals.append(cash)
        index_ts.append(ts)

    if position is not None:
        last = work.iloc[-1]
        exit_price = float(last["close"])
        gross = exit_price * position.shares
        comm = commission(position.shares)
        cash += gross - comm
        commission_paid += comm
        cost = position.entry_price * position.shares
        pnl = gross - comm - cost - position.entry_commission
        trades.append(
            Trade(
                position.symbol,
                position.entry_ts,
                position.entry_price,
                pd.Timestamp(last["ts"]),
                exit_price,
                position.shares,
                "time_flat",
                position.entry_signal_ts,
                position.entry_signal_kind,
                float(pnl),
                float(pnl / cost * 10000 if cost > 0 else 0.0),
                int((pd.Timestamp(last["ts"]) - position.entry_ts).total_seconds() // 60),
            )
        )
        equity_vals[-1] = cash

    index = pd.DatetimeIndex(index_ts, tz="UTC")
    return BacktestResult(trades, pd.Series(equity_vals, index=index, name="equity"), pd.Series(cash_vals, index=index, name="cash"), commission_paid, slippage_paid, skipped, len(entry_signals))
