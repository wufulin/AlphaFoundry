# TSLA 缠论第一阶段回测审核

## 诚实化自评

- 当前实现完成第一阶段系统骨架与可测试闭环。
- 未来函数审计覆盖已知结构、信号 evidence 与成交时序模式；不能宣称绝对无未来函数。
- 真实 TSLA 数据、样本内外、monkey 1000 次正式检验与 walk-forward 正式输出需要外部数据源和凭证后运行。

## 稳健性审核字段

- monkey permutation: `sharpe_percentile_rank`、`significant_sharpe_at_5pct`、`n_permutations`
- walk-forward: `n_windows`、`positive_return_pct`、`worst_window_return`、`worst_window_drawdown`
- OOS: `trade_count`、`average_trade_bps` 与 `2x` 单边成本
- 总裁决: `chanback.backtest.validation.overall_verdict`

## 参数冻结

默认冻结参数位于 `configs/tsla_chanlun.yml`，包括 `tolerance_bps`、`divergence_ratio`、`stop_buffer_bps`、`max_holding_days`、`gap_slip_bps` 与 `risk_per_trade`。
