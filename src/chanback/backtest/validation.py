from __future__ import annotations


def overall_verdict(monkey_result: dict, wf_summary: dict, oos_metrics: dict, single_side_cost_bps: float) -> dict:
    checks = {
        "monkey_significant": bool(monkey_result["significant_sharpe_at_5pct"]),
        "walk_forward_stable": wf_summary.get("return_consistency") == "pass",
        "oos_adequate": oos_metrics["trade_count"] >= 30 and oos_metrics["average_trade_bps"] > 2 * single_side_cost_bps,
    }
    reasons = [
        f"monkey: {'显著' if checks['monkey_significant'] else '不显著'} (sharpe percentile={monkey_result['sharpe_percentile_rank']:.2f})",
        f"walk-forward: {wf_summary.get('positive_return_pct', 0):.0%} 窗口正收益",
        f"OOS: trade_count={oos_metrics['trade_count']}, avg_bps={oos_metrics['average_trade_bps']:.1f} vs 阈值 {2 * single_side_cost_bps:.1f}",
    ]
    return {"verdict": "pass" if all(checks.values()) else "fail", "checks": checks, "reasons": reasons}
