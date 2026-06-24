import pandas as pd

from chanback.backtest.orders import BacktestResult
from chanback.reporting.report import write_report


class EmptyView:
    def all_pens(self):
        return []

    def all_centers(self):
        return []


def test_report_html_contains_plotly_and_metrics(tmp_path):
    ts = pd.date_range("2024-01-02T14:30:00+00:00", periods=2, freq="min")
    bars = pd.DataFrame({"ts": ts, "open": [1, 2], "high": [2, 3], "low": [0, 1], "close": [1.5, 2.5]})
    result = BacktestResult([], pd.Series([100, 101], index=ts, name="equity"), pd.Series([100, 100], index=ts), 0, 0, 0, 0)
    out = tmp_path / "report.html"

    write_report(bars, EmptyView(), result, {"total_return": 0.01, "sharpe": 1.2, "max_drawdown": -0.01}, out)

    html = out.read_text()
    assert "Plotly.newPlot" in html
    assert "TSLA ChanLun" in html
