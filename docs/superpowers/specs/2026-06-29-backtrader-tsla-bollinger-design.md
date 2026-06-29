# Backtrader TSLA 布林带突破回测设计

## 背景

仓库现有 `chanback` 回测主线以缠论结构为核心：`pipeline.py` 串联 1m 数据读取、RTH 过滤、多周期重采样、缠论结构识别、未来函数审计、自写撮合引擎、指标和报告。新需求是基于 TSLA 增加一条 Backtrader 回测线，策略使用布林带宽低分位后的突破信号，并按四个样本阶段输出结果。

本设计明确把 Backtrader 策略作为独立策略线实现，避免与现有缠论信号、缠论审计和自写撮合引擎混在一起。

## 目标

- 新增一个独立 Backtrader 回测入口，用于 TSLA 布林带突破策略。
- 默认策略为 `BandWidth 低分位 + 收盘突破上轨 + 成交量确认` 的纯多版本。
- 样本固定拆成 `2015-2019`、`2020-2021`、`2022-2023`、`2024-2026` 四段分别回测。
- 输出单独目录，包含每段指标、交易明细和汇总文件。
- 用测试覆盖信号触发、成交量过滤、样本拆分和 CLI 输出，不依赖真实 TSLA 数据联网下载。

## 非目标

- 不改写或替换现有缠论回测。
- 不把 Backtrader 引入现有 `run_pipeline` / `run_daily_pipeline`。
- 第一版不做做空、不做多标的组合、不做参数网格优化。
- 第一版不下载真实 TSLA 数据；真实数据仍由用户通过 `--input` 传入。

## 推荐方案

采用新增模块加新增 CLI 命令的方式：

- `chanback.backtrader_engine` 或同级包：封装 Backtrader 数据适配、策略类、分段执行和输出。
- `configs/tsla_backtrader_bollinger.yml`：保存默认参数。
- `chanback.cli` 新增命令，例如 `run-backtrader-bollinger`。
- `tests/backtrader/` 新增独立测试，避免和 `tests/backtest/` 中现有自写引擎测试混淆。

该方案的优点是边界清楚：缠论路径继续保持 `chanback.chanlun`、`chanback.strategy`、`chanback.backtest`、`chanback.pipeline`；Backtrader 路径只复用标准化 OHLCV 数据约定和 CLI 风格。

## 策略规则

第一版只实现纯多 TSLA：

1. 输入为日线或已聚合到目标周期的 OHLCV 数据，至少包含 `symbol`、`ts`、`open`、`high`、`low`、`close`、`volume`。
2. 默认布林带参数为 `period=20`、`devfactor=2.0`。
3. `BandWidth = (top - bot) / mid`。
4. 低波动压缩条件：当前 `BandWidth` 小于等于过去 `lookback=120` 个有效 `BandWidth` 的 `quantile=0.10` 分位。
5. 突破条件：收盘价上穿或收在上轨上方。
6. 成交量确认：当前成交量大于等于 `volume_sma_period=20` 的均量乘以 `volume_multiplier=1.2`。
7. 入场：无持仓且上述条件同时满足时，在 Backtrader 默认执行模型下发市价买单。
8. 出场：
   - 收盘价跌破中轨；
   - 或触发 ATR trailing stop；
   - 或分段样本结束时由 Backtrader 平仓或统计最终权益。

默认资金参数使用配置控制：初始资金、每次买入仓位比例、手续费、滑点。第一版优先用简单百分比仓位，保证行为可测、易解释。

## 样本拆分

固定拆分为四段：

- `2015-2019`: `2015-01-01` 至 `2019-12-31`
- `2020-2021`: `2020-01-01` 至 `2021-12-31`
- `2022-2023`: `2022-01-01` 至 `2023-12-31`
- `2024-2026`: `2024-01-01` 至 `2026-12-31`

分段过滤使用输入数据的 UTC 时间戳日期。每段数据不足以计算指标时，仍输出该段结果，交易数为 0，并在指标中体现样本 bar 数。

## 输出

Backtrader 输出目录与缠论输出分离，例如：

```text
outputs/tsla_backtrader_bollinger/
```

每段输出：

- `segments/<segment>/metrics.json`
- `segments/<segment>/trades.csv`
- `segments/<segment>/equity.csv`

汇总输出：

- `summary.csv`
- `summary.json`

指标至少包含：

- 样本起止日期
- bar 数
- 初始资金
- 期末权益
- 总收益
- 最大回撤
- 交易次数
- 胜率
- benchmark buy-and-hold 收益

## CLI

新增命令示例：

```sh
chanback run-backtrader-bollinger \
  --input data/cache/TSLA_daily.parquet \
  --symbol TSLA \
  --out outputs/tsla_backtrader_bollinger \
  --config configs/tsla_backtrader_bollinger.yml
```

CLI 行为：

- 读取 YAML 配置。
- 加载 CSV 或 Parquet。
- 过滤 `symbol`。
- 按四段样本分别运行 Backtrader。
- 写出每段结果与汇总。
- 打印输出目录和总交易数。

## 测试策略

新增测试使用合成数据，不依赖网络和真实 TSLA 文件：

- 指标单元测试：BandWidth 低分位与成交量确认能触发一次买入。
- 过滤测试：成交量不足时不触发买入。
- 分段测试：输入跨多个年份时按四段生成结果。
- 输出测试：pipeline 或 CLI 写出 `metrics.json`、`trades.csv`、`summary.csv`。
- 依赖边界测试：现有 `run_pipeline` 和 `run_daily_pipeline` 测试保持不变，证明缠论路径未被混入 Backtrader。

## 架构影响

本次变更会影响架构文档，因为新增了：

- Backtrader 外部依赖。
- 独立策略执行路径。
- 新 CLI 命令。
- 新配置文件和输出约定。

实现完成后需要更新 `docs/architecture.md`，说明缠论路径和 Backtrader 路径的模块边界、数据流、输出文件和风险假设。

## 风险与假设

- Backtrader 当前未安装在现有环境中，需要加入项目依赖并更新 lock 文件；若无网络，可能需要用户允许依赖同步。
- Backtrader 的市价单撮合语义与现有自写引擎不同，指标不可与缠论回测直接逐笔对齐，只能作为独立策略结果比较。
- 输入数据必须是复权 OHLCV，尤其 TSLA 经历拆股；本系统不会在第一版中校验复权质量。
- `2024-2026` 段在当前日期 `2026-06-29` 尚未自然完整，真实回测只覆盖输入文件中已有数据。
