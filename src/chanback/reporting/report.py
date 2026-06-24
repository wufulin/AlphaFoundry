from __future__ import annotations

from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from chanback.backtest.orders import BacktestResult


# 报告仅供可视化：bar/笔/中心过多时抽稀与合并，避免 plotly 逐 trace deepcopy 卡死（不影响回测数值）
_MAX_POINTS = 8000   # candlestick / equity 最大点数
_MAX_PENS = 2000     # 最多画多少根笔（取最近）
_MAX_CENTERS = 500   # 最多画多少个中枢
_MAX_TRADES = 400    # 最多标注多少笔成交


def write_report(bars: pd.DataFrame, view, result: BacktestResult, metrics: dict, out_path: Path) -> None:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3], vertical_spacing=0.08, subplot_titles=("Price + ChanLun + Trades", "Equity"))

    plot_bars = _downsample(bars, _MAX_POINTS)
    fig.add_trace(go.Candlestick(x=plot_bars["ts"], open=plot_bars["open"], high=plot_bars["high"], low=plot_bars["low"], close=plot_bars["close"], name="1m"), row=1, col=1)

    _add_chanlun_overlays(fig, view, row=1)

    # entry/exit 用 markers trace（2 个），而非逐个 add_vline——每个 add_vline 触发 fig 重验证，O(n²)
    trades = result.trades if len(result.trades) <= _MAX_TRADES else result.trades[-_MAX_TRADES:]
    if trades:
        fig.add_trace(go.Scatter(x=[t.entry_ts for t in trades], y=[t.entry_price for t in trades], mode="markers", marker=dict(color="green", size=10, symbol="triangle-up"), name="entry", showlegend=False), row=1, col=1)
        fig.add_trace(go.Scatter(x=[t.exit_ts for t in trades], y=[t.exit_price for t in trades], mode="markers", marker=dict(color="red", size=10, symbol="triangle-down"), name="exit", showlegend=False), row=1, col=1)

    eq = _downsample(result.equity_curve, _MAX_POINTS)
    fig.add_trace(go.Scatter(x=eq.index, y=eq.values, name="equity", line_color="blue"), row=2, col=1)

    fig.update_layout(title=f"TSLA ChanLun | return={metrics['total_return']:.2%} sharpe={metrics['sharpe']:.2f} mdd={metrics['max_drawdown']:.2%}", xaxis_rangeslider_visible=False, template="plotly_dark")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(fig.to_html(include_plotlyjs="cdn"), encoding="utf-8")


def _downsample(obj, max_points: int):
    """等间距抽稀到 max_points 以内；不足原样返回（支持 DataFrame / Series）。"""
    n = len(obj)
    if n <= max_points:
        return obj
    return obj.iloc[:: max(1, n // max_points)]


def _add_chanlun_overlays(fig, view, row: int) -> None:
    # 所有笔合并成单条 Scatter（None 分隔各段），而非每笔一个 trace——逐 trace deepcopy 是原瓶颈
    pens = list(view.all_pens())
    if len(pens) > _MAX_PENS:
        pens = pens[-_MAX_PENS:]
    xs: list = []
    ys: list = []
    for pen in pens:
        xs += [pen.start.pivot_ts, pen.end.pivot_ts, None]
        ys += [pen.start.price, pen.end.price, None]
    if xs:
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(width=1, color="rgba(255,255,255,0.55)"), name="pens", showlegend=False, connectgaps=False), row=row, col=1)

    # centers 用 shapes list 一次传（update_layout），而非逐个 add_shape（O(n²)）
    centers = list(view.all_centers())
    if len(centers) > _MAX_CENTERS:
        centers = centers[-_MAX_CENTERS:]
    if centers:
        fig.update_layout(shapes=[
            dict(type="rect", xref="x", yref="y", x0=c.start_ts, x1=c.end_ts, y0=c.zd, y1=c.zg,
                 line=dict(color="rgba(255,165,0,0.55)", width=1), fillcolor="rgba(255,165,0,0.12)")
            for c in centers
        ])
