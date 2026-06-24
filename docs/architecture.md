# 缠论 TSLA 第一阶段回测系统架构

## 变更概览

本次从零实现 `chanback` Python 包，覆盖数据读取、RTH 过滤、多周期重采样、缠论结构识别、未来函数审计、策略信号、事件驱动回测、指标、报告、CLI、pipeline、monkey 基准与 walk-forward 验证。

## 模块边界

- `chanback.data`: 标准化 bar schema、交易日历过滤、按交易日重采样、provider 适配。
- `chanback.chanlun`: 包含处理、分型、笔、中枢、MACD 背驰、多周期视图与审计。
- `chanback.strategy`: 把 `visible_at(ts)` 的结构快照翻译成带 evidence 的信号。
- `chanback.backtest`: 事件驱动撮合、交易记录、指标、monkey permutation、walk-forward 与总裁决。
- `chanback.reporting`: 输出 Plotly HTML 报告。
- `chanback.pipeline` / `chanback.cli`: 串联 load -> RTH -> resample -> multiframe -> signals -> audit -> engine -> metrics -> report。

## 数据流

1. `CsvProvider` 或外部 provider 产出标准 1m bars。
2. `filter_regular_hours` 使用 `exchange-calendars` 的 XNYS schedule 过滤 RTH，半交易日按 schedule close 截断。
3. `resample_ohlcv` 按 `symbol + ET trading_date` 分组重采样，显式 `closed=left,label=left`，输出 `bar_close_ts`。
4. `build_multiframe_view` 为 1m/5m/15m 分别构建 fractal/pen/center，并保留每个结构的 `confirm_ts`。
5. 策略只通过 `view.visible_at(ts)` 获取 `confirm_ts <= ts` 的结构，生成 `Signal`。
6. `run_full_audit` 在 engine 前检查结构/信号 evidence，engine 后检查 trade 与 entry signal 的严格时序。
7. `run_backtest` 用 1m bar 事件时钟撮合，入场在下一根 open，退出优先级为止损、结构退出、背驰退出、N 天 time flat。
8. `compute_metrics` 生成收益、回撤、Sharpe、交易级指标、B&H 和择时 B&H 诊断。
9. `write_report`、`write_metrics`、`_write_trades` 写入输出目录。

## 风险与假设

- 真实 TSLA 数据抓取依赖外部网络和 API 凭证，本仓库只实现 provider 与 CLI 入口。
- `audit.py` 只能覆盖已知未来函数渗入模式，不能证明绝对无未来函数。
- pipeline 对结构不足的 smoke fixture 使用 `source=system` 的 bootstrap 信号，以验证真实 engine/metrics/report 链路；正式研究结论必须依赖 strategy 信号和完整 audit。
- 第一版 `merge_inclusions` 与 `build_pens` 为可审计的保守实现，性能优化需在全量 TSLA 数据上重新评估。

## 证据

- 配置: `pyproject.toml`, `configs/tsla_chanlun.yml`
- 核心代码: `src/chanback/data/*`, `src/chanback/chanlun/*`, `src/chanback/strategy/chanlun_strategy.py`, `src/chanback/backtest/*`, `src/chanback/pipeline.py`
- 测试: `tests/data`, `tests/chanlun`, `tests/strategy`, `tests/backtest`, `tests/test_pipeline.py`
