from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd


def write_research_outputs(payload: dict, output_dir: Path) -> None:
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    _write_json(output_dir / "metadata.json", payload.get("metadata", {}))
    _write_json(output_dir / "best_params.json", payload.get("best_params", {}))
    _write_table(output_dir / "data_quality.csv", payload.get("data_quality", []))
    _write_table(output_dir / "optimization_results.csv", payload.get("optimization_results", []))
    _write_table(output_dir / "sensitivity.csv", payload.get("sensitivity", []))
    _write_table(output_dir / "split_metrics.csv", payload.get("split_metrics", []))
    _write_table(output_dir / "segment_metrics.csv", payload.get("segment_metrics", []))
    _write_table(output_dir / "benchmark_metrics.csv", payload.get("benchmark_metrics", []))
    _write_table(output_dir / "equity_curve.csv", payload.get("equity_curve", []))
    _write_table(output_dir / "drawdown_curve.csv", payload.get("drawdown_curve", []))
    _write_table(output_dir / "trades.csv", payload.get("trades", []))
    _write_table(output_dir / "signals.csv", payload.get("signals", []))
    (output_dir / "report.md").write_text(build_markdown_report(payload), encoding="utf-8")


def build_markdown_report(payload: dict) -> str:
    metadata = payload.get("metadata", {})
    best = payload.get("best_params", {})
    split_metrics = payload.get("split_metrics", [])
    benchmark_metrics = payload.get("benchmark_metrics", [])
    test_sharpe = payload.get("test_sharpe", "")
    test_excess = payload.get("test_excess_return", "")
    conclusion = _conclusion(test_sharpe, test_excess)
    return "\n".join(
        [
            "# Backtrader TSLA Bollinger Research",
            "",
            "## Metadata",
            f"- Symbol: {metadata.get('symbol', '')}",
            f"- Data source: {metadata.get('data_source', '')}",
            f"- Timeframe: {metadata.get('target_timeframe', '')}",
            f"- Costs included: {metadata.get('costs_included', True)}",
            "",
            "## Best Parameters",
            json.dumps(best, ensure_ascii=False, indent=2),
            "",
            "## Split Performance",
            _markdown_rows(split_metrics, "split"),
            "",
            "## Benchmark Comparison",
            _markdown_rows(benchmark_metrics, "name"),
            "",
            "## Robustness",
            "Sensitivity rows are written to `sensitivity.csv`; parameter selection uses train and validation only.",
            "",
            "## Market-State Notes",
            "The strategy is designed for volatility compression followed by directional expansion. It can fail in choppy false-breakout regimes, gap moves, and trendless low-liquidity periods.",
            "",
            "## Conclusion",
            conclusion,
            "",
        ]
    )


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(_jsonable(data), ensure_ascii=False, indent=2), encoding="utf-8")


def _write_table(path: Path, rows) -> None:
    data = _rows(rows)
    pd.DataFrame(data).to_csv(path, index=False)


def _rows(value) -> list[dict]:
    if isinstance(value, pd.DataFrame):
        return value.to_dict(orient="records")
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        return [value]
    return []


def _markdown_rows(rows, label: str) -> str:
    data = _rows(rows)
    if not data:
        return "- No rows."
    lines = []
    for row in data[:8]:
        name = row.get(label, row.get("params_id", "row"))
        total = row.get("total_return", row.get("validation_excess_return", ""))
        sharpe = row.get("sharpe", row.get("validation_sharpe", ""))
        lines.append(f"- {name}: total_return={total}, sharpe={sharpe}")
    return "\n".join(lines)


def _conclusion(test_sharpe, test_excess) -> str:
    try:
        improved = float(test_sharpe) > 0 and float(test_excess) > 0
    except (TypeError, ValueError):
        improved = False
    if improved:
        return "The selected parameters improved out-of-sample risk-adjusted excess return after costs in this run."
    return "The selected parameters did not prove a positive out-of-sample risk-adjusted excess return in this run; inspect benchmark and sensitivity outputs before further tuning."


def _jsonable(value):
    if isinstance(value, pd.DataFrame):
        return value.to_dict(orient="records")
    if isinstance(value, pd.Series):
        return value.to_dict()
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value
