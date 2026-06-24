from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from chanback.backtest.orders import BacktestResult


def write_report(bars: pd.DataFrame, view, result: BacktestResult, metrics: dict, out_path: Path) -> None:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3], vertical_spacing=0.08, subplot_titles=("Price + ChanLun + Trades", "Equity"))
    fig.add_trace(go.Candlestick(x=bars["ts"], open=bars["open"], high=bars["high"], low=bars["low"], close=bars["close"], name="1m"), row=1, col=1)
    _add_chanlun_overlays(fig, view, row=1)
    for trade in result.trades:
        fig.add_vline(x=trade.entry_ts, line_dash="dot", line_color="green", row=1, col=1)
        fig.add_vline(x=trade.exit_ts, line_dash="dot", line_color="red", row=1, col=1)
    fig.add_trace(go.Scatter(x=result.equity_curve.index, y=result.equity_curve.values, name="equity", line_color="blue"), row=2, col=1)
    fig.update_layout(title=f"TSLA ChanLun | return={metrics['total_return']:.2%} sharpe={metrics['sharpe']:.2f} mdd={metrics['max_drawdown']:.2%}", xaxis_rangeslider_visible=False, template="plotly_dark")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(fig.to_html(include_plotlyjs="cdn"), encoding="utf-8")


def _add_chanlun_overlays(fig, view, row: int) -> None:
    for pen in view.all_pens():
        fig.add_trace(go.Scatter(x=[pen.start.pivot_ts, pen.end.pivot_ts], y=[pen.start.price, pen.end.price], mode="lines", line=dict(width=1, color="rgba(255,255,255,0.55)"), name=f"pen-{pen.direction}", showlegend=False), row=row, col=1)
    for center in view.all_centers():
        fig.add_shape(type="rect", x0=center.start_ts, x1=center.end_ts, y0=center.zd, y1=center.zg, line=dict(color="rgba(255,165,0,0.55)", width=1), fillcolor="rgba(255,165,0,0.12)", row=row, col=1)
