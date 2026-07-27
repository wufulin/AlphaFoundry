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
    _write_table(output_dir / "cost_sensitivity.csv", payload.get("cost_sensitivity", []))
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
    cost_sensitivity = payload.get("cost_sensitivity", [])
    test_sharpe = payload.get("test_sharpe", "")
    test_excess = payload.get("test_excess_return", "")
    conclusion = _conclusion(split_metrics, test_sharpe, test_excess)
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
            "## Cost Sensitivity",
            _markdown_rows(cost_sensitivity, "split"),
            "",
            "## Robustness",
            "Parameter selection uses dimensionless cross-development-fold robustness ranks. Test and forward remain excluded from selection. Parameter and cost stress details are written to `sensitivity.csv` and `cost_sensitivity.csv`.",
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
        alpha = row.get("annualized_alpha", row.get("validation_annualized_alpha", ""))
        beta_ir = row.get(
            "beta_adjusted_information_ratio",
            row.get("validation_beta_adjusted_information_ratio", ""),
        )
        cost = row.get("slippage_bps", "")
        lines.append(
            f"- {name}: total_return={total}, sharpe={sharpe}, "
            f"annualized_alpha={alpha}, beta_adjusted_ir={beta_ir}, slippage_bps={cost}"
        )
    return "\n".join(lines)


def _conclusion(split_metrics, test_sharpe="", test_excess="") -> str:
    oos_rows = [row for row in _rows(split_metrics) if row.get("split") in {"test", "forward"}]
    if not oos_rows and test_sharpe != "" and test_excess != "":
        oos_rows = [{"split": "test", "sharpe": test_sharpe, "excess_return": test_excess}]
    passed = [
        row.get("split", "row")
        for row in oos_rows
        if _risk_adjusted_oos_passed(row)
    ]
    failed = [row.get("split", "row") for row in oos_rows if row.get("split", "row") not in passed]
    if oos_rows and not failed:
        return "The selected parameters produced positive beta-adjusted information ratio, annualized alpha, and volatility-matched excess return across the out-of-sample splits in this run."
    if passed:
        return (
            "The selected parameters were mixed out-of-sample: "
            f"{', '.join(passed)} passed the beta-adjusted information-ratio, alpha, and volatility-matched excess-return check, "
            f"but {', '.join(failed)} did not. Treat this as a research candidate, not a durable edge yet."
        )
    return "The selected parameters did not prove a positive out-of-sample risk-adjusted excess return in this run; inspect benchmark and sensitivity outputs before further tuning."


def _risk_adjusted_oos_passed(row: dict) -> bool:
    if "beta_adjusted_information_ratio" in row or "annualized_alpha" in row:
        return (
            _to_float(row.get("beta_adjusted_information_ratio")) > 0
            and _to_float(row.get("annualized_alpha")) > 0
            and _to_float(row.get("volatility_matched_excess_return")) > 0
        )
    return _to_float(row.get("sharpe")) > 0 and _to_float(row.get("excess_return")) > 0


def _to_float(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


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
