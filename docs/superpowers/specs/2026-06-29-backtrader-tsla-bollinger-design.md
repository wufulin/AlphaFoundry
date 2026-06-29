# Backtrader TSLA 布林带突破回测设计

## 背景

仓库现有 `chanback` 回测主线以缠论结构为核心：`pipeline.py` 串联 1m 数据读取、RTH 过滤、多周期重采样、缠论结构识别、未来函数审计、自写撮合引擎、指标和报告。新目标是在不混入缠论回测路径的前提下，新增一条基于 Alpaca Markets 数据和 Backtrader 的 TSLA 布林带突破研究流水线，核心信号为 `BandWidth 低分位 + 上/下轨突破 + 成交量确认`。

本设计覆盖数据获取/缓存/清洗、策略执行、参数优化、基准对比、样本内外验证、报告输出和架构文档更新。目标不是追求样本内最高收益，而是在扣除交易成本和滑点后，尽量提高样本外风险调整超额收益。

## 目标

- 使用 Alpaca Markets 作为唯一行情数据源，优先复用仓库已有 `AlpacaProvider`、`CsvProvider`、标准 OHLCV schema、RTH 过滤和重采样工具。
- 新增独立 Backtrader 策略线，不改写现有缠论信号、缠论审计和自写撮合引擎。
- 策略支持上轨突破做多、下轨跌破做空；当配置禁用做空时，下轨跌破只触发空仓或多头退出。
- 明确处理 Alpaca 数据的 UTC 时间戳、纽约交易日、复权/拆股、成交量、缺失 K 线、盘前盘后过滤和 K 线周期。
- 支持参数网格优化、训练/验证/样本外测试划分、约束过滤、稳健性/敏感性分析。
- 输出策略、基准和消融版本的指标、权益曲线、回撤曲线、交易明细、信号样例和数据元信息。
- 所有新增脚本、配置和报告输出可复现，并通过测试覆盖关键行为。

## 非目标

- 不引入 yfinance、akshare、tushare 或其他行情源。
- 不把 Backtrader 路径塞进现有 `run_pipeline` / `run_daily_pipeline`。
- 不做实时下单或 Alpaca 交易执行；本次只做离线研究回测。
- 不承诺参数一定优于买入持有；报告必须如实说明样本外扣费后是否有提升。

## 推荐架构

采用独立包加 CLI 的方式：

- `src/chanback/backtrader_bollinger/data.py`：读取缓存或调用已有 provider 获取 Alpaca 数据，做 symbol 过滤、UTC 归一化、RTH 过滤、重采样和数据质量诊断。
- `src/chanback/backtrader_bollinger/strategy.py`：Backtrader 策略类、指标计算、信号记录、入场/出场和风控。
- `src/chanback/backtrader_bollinger/runner.py`：单参数组合回测、分段回测、基准回测和结果收集。
- `src/chanback/backtrader_bollinger/optimize.py`：参数网格、训练/验证/测试拆分、约束过滤、参数选择和敏感性分析。
- `src/chanback/backtrader_bollinger/metrics.py`：收益、回撤、Sharpe、Calmar、胜率、盈亏比、换手率、超额收益、信息比率等指标。
- `src/chanback/backtrader_bollinger/report.py`：写出 JSON/CSV/HTML 或 Markdown 报告文件。
- `configs/tsla_backtrader_bollinger.yml`：默认数据、策略、风控、成本、优化、基准和输出配置。
- `chanback.cli` 新增 `run-backtrader-bollinger` 命令。
- `tests/backtrader_bollinger/` 新增独立测试，避免与 `tests/backtest/` 的自写引擎测试混淆。

该方案保留现有缠论边界：`chanback.chanlun`、`chanback.strategy`、`chanback.backtest`、`chanback.pipeline` 继续服务原有系统；新路径只复用数据层、配置读取风格和 CLI 组织方式。

## 数据设计

### 数据来源与缓存

默认数据来源为 Alpaca Markets：

- 若 CLI 传入 `--input`，读取已有 CSV/Parquet 缓存，仍要求该缓存来自 Alpaca。
- 若未传入 `--input`，CLI 通过 `--provider alpaca --start --end --cache <path>` 调用现有 `_make_provider` / `AlpacaProvider` 获取数据并写入缓存。
- 需要环境变量：`APCA_API_KEY_ID`、`APCA_API_SECRET_KEY`；如使用 paper/live endpoint，则沿用 Alpaca SDK 或环境中的 `APCA_API_BASE_URL`。
- 缓存文件写入 `data/cache/` 下，由 `.gitignore` 排除，输出报告记录实际读取的缓存路径、数据来源、symbol、时间范围、K 线周期和复权方式。

### 时间戳、时区和交易时段

- 所有输入 `ts` 统一通过 `pd.to_datetime(..., utc=True)` 转为 UTC。
- 纽约交易日按 `America/New_York` 计算，复用 `filter_regular_hours` 和 `resample_daily` / `resample_ohlcv`。
- 默认只包含 XNYS regular trading hours，不包含盘前盘后；若配置允许 extended hours，报告必须显式标注。
- 策略信号只使用已完成 K 线的收盘价确认，订单在下一根可交易 K 线执行，避免盘中假突破和 look-ahead bias。

### 复权、拆股和字段

- `AlpacaProvider` 扩展为接受 `timeframe` 和 `adjustment` 初始化参数，并保持现有默认行为兼容；默认记录 `adjustment: split`。
- 标准字段仍为 `symbol`、`ts`、`open`、`high`、`low`、`close`、`volume`，可附加 `source`、`adjusted`、`bar_close_ts` 和数据质量字段。
- TSLA 拆股影响必须在报告元信息中说明：输入数据要求为拆股复权口径，本系统第一版只记录和传递复权口径，不独立校验供应商复权正确性。

### K 线周期与缺失 K 线

- 默认输入周期为 Alpaca `1Min`，默认研究周期为 `1D`，从 1m 缓存经 RTH 过滤后重采样得到；若读取已缓存日线，配置必须显式设置 `input_timeframe: 1D`。
- 如果输入为 intraday，先过滤 RTH，再按配置重采样；成交量按周期求和。
- 数据质量诊断输出每段样本的 bar 数、起止日期、缺失交易日或缺失 intraday bar 估计、重复 timestamp 数、空值数量。
- 缺失 K 线不前向填充 OHLCV；指标 warmup 期不足时不产生信号。

### 成交量异常处理

- 成交量用于确认突破，原始 `volume` 保留。
- 可配置 `volume_winsorize_quantile` 对成交量确认序列做上限裁剪，默认 `null` 表示关闭，避免单根异常 K 线污染均量。
- 报告记录是否启用 winsorize、阈值和裁剪后的有效成交量统计。

## 策略规则

### 指标

对目标 K 线计算：

- 中轨：`N` 周期简单移动均线。
- 上轨/下轨：中轨 ± `K` 倍标准差。
- `BandWidth = (upper_band - lower_band) / middle_band`。
- `%b = (close - lower_band) / (upper_band - lower_band)`，用于诊断和信号样例，不作为默认入场硬条件。
- ATR：用于固定或移动止损。
- 成交量均线：`V` 周期均量，可对确认用成交量先做 winsorize。

### 波动率压缩

- `BandWidth` 的滚动窗口为 `M`。
- 低分位条件为当前 `BandWidth` 小于等于过去 `M` 根有效 `BandWidth` 的 `q` 分位值。
- 为避免“当前 K 线同时决定阈值和突破”带来的乐观偏差，分位阈值使用截至上一根 K 线的滚动分布；当前 K 线只用于突破确认。

### 入场

- 做多：无多头持仓，上一根已确认处于 BandWidth 低分位压缩状态，当前收盘价有效突破上轨，且当前成交量大于等于 `volume_sma * volume_multiplier`。
- 做空：无空头持仓，上一根已确认处于 BandWidth 低分位压缩状态，当前收盘价有效跌破下轨，且成交量确认通过。
- 如果 `allow_short=false`，下轨跌破只做两件事：退出已有多头；空仓时记录 rejected short signal，不开空。
- 有效突破默认使用收盘价确认，可配置最小突破幅度 bps，避免刚好贴线的噪音信号。

### 风控与退出

- 固定止损：入场价按配置 bps 或 ATR 倍数设置。
- ATR 移动止损：持仓后按有利方向更新，不向不利方向放宽。
- 中轨失败退出：多头收盘跌回中轨下方退出，空头收盘站回中轨上方退出。
- 最大持仓天数：超过配置天数强制退出。
- 单笔风险上限、最大仓位比例、最小交易单位、最大同时持仓数量通过配置约束；TSLA 单标的默认最大同时持仓数为 1。
- 成本模型包含 Alpaca 美股佣金口径配置、每股或最低佣金、滑点 bps；即使 Alpaca 股票交易可零佣金，默认仍保留滑点。

## 参数优化与防过拟合

### 可调参数

- `bb_period`: 布林周期 `N`。
- `bb_devfactor`: 标准差倍数 `K`。
- `bandwidth_lookback`: BandWidth 分位窗口 `M`。
- `bandwidth_quantile`: 低分位阈值 `q`。
- `volume_sma_period`: 成交量均线窗口 `V`。
- `volume_multiplier`: 成交量确认倍数。
- `atr_period`、`stop_loss_atr`、`trailing_atr`、`take_profit_atr`、`max_holding_days`。
- `breakout_buffer_bps`、`risk_per_trade`、`max_position_pct`、`allow_short`。

### 样本划分

固定输出四个报告分段：

- `2015-2019`: `2015-01-01` 至 `2019-12-31`
- `2020-2021`: `2020-01-01` 至 `2021-12-31`
- `2022-2023`: `2022-01-01` 至 `2023-12-31`
- `2024-2026`: `2024-01-01` 至 `2026-12-31`

默认优化划分：

- 训练集：`2015-2019`
- 验证集：`2020-2021`
- 样本外测试集：`2022-2023`
- 最新前推观察集：`2024-2026`，不参与参数选择，只做最终报告。

参数选择只能使用训练集和验证集。测试集和前推观察集只运行一次并报告结果，不允许反复调参。

### 选择目标与约束

优化目标为验证集扣费后、相对 buy-and-hold 的风险调整超额收益，优先使用 Sharpe、Calmar、信息比率和超额收益组合评分。

约束包括：

- 最大回撤不得超过配置阈值。
- 交易次数不得低于配置下限，避免偶然命中。
- 换手率不得超过配置上限，避免交易成本吞噬。
- 样本内和验证集指标不能严重背离；过度依赖单一阶段的组合标记为不稳健。

### 稳健性分析

- 输出最优参数附近的敏感性表，例如对 `bb_period`、`bb_devfactor`、`bandwidth_quantile`、`volume_multiplier` 做邻域扰动。
- 报告不仅展示单点最优，也展示稳健区域；最终推荐参数优先选择验证集表现稳定的区域，而不是单点尖峰。

## 基准与消融对比

必须输出以下对比：

- Buy and hold。
- 无成交量确认版本。
- 无 BandWidth 低分位过滤版本。
- 唐奇安通道突破版本；第一版在 Backtrader 路径中实现最小可比版本。

每个基准使用相同数据、成本、滑点和样本划分，输出相同指标，并计算相对主策略的差异。

## 输出与报告

输出目录示例：

```text
outputs/tsla_backtrader_bollinger/
```

核心文件：

- `metadata.json`：symbol、时间范围、K 线周期、数据来源、缓存路径、复权方式、是否 RTH、成本和滑点设置。
- `data_quality.csv` / `data_quality.json`：每段样本数据质量诊断。
- `best_params.json`：最优参数、选择依据、约束通过情况。
- `optimization_results.csv`：所有参数组合在训练/验证集上的指标和是否通过约束。
- `sensitivity.csv`：关键参数邻域敏感性。
- `split_metrics.csv`：训练、验证、样本外测试、前推观察各阶段指标。
- `segment_metrics.csv`：`2015-2019`、`2020-2021`、`2022-2023`、`2024-2026` 四段指标。
- `benchmark_metrics.csv`：主策略和各基准对比。
- `equity_curve.csv`：权益曲线。
- `drawdown_curve.csv`：回撤曲线。
- `trades.csv`：交易明细。
- `signals.csv`：信号样例和 rejected signal。
- `report.md`：人可读总结。

指标至少包含：

- 年化收益、总收益、相对 buy-and-hold 超额收益。
- 最大回撤、Sharpe、Calmar、信息比率。
- 胜率、盈亏比、profit factor、交易次数、平均持仓天数。
- 换手率、佣金、滑点、成本后收益。
- 多头/空头分别的交易统计；若 `allow_short=false`，报告 rejected short signal 数量。

报告必须明确说明策略在哪些市场状态下有效、哪些情况下失效，并总结是否真的提高了样本外、扣费后的风险调整超额收益；如果没有提高，也要解释原因和下一步方向。

## CLI

新增命令示例：

```sh
chanback run-backtrader-bollinger \
  --symbol TSLA \
  --start 2015-01-01 \
  --end 2026-06-29 \
  --provider alpaca \
  --cache data/cache/TSLA_1m.parquet \
  --out outputs/tsla_backtrader_bollinger \
  --config configs/tsla_backtrader_bollinger.yml
```

也支持完全复现的缓存输入：

```sh
chanback run-backtrader-bollinger \
  --input data/cache/TSLA_1m.parquet \
  --symbol TSLA \
  --out outputs/tsla_backtrader_bollinger \
  --config configs/tsla_backtrader_bollinger.yml
```

CLI 行为：

- 读取 YAML 配置。
- 若传入缓存输入，直接读取 CSV/Parquet；否则通过 AlpacaProvider 获取并写缓存。
- 过滤 symbol，归一化 timestamp 和 OHLCV 字段。
- 按配置过滤 RTH、重采样到目标 K 线周期。
- 运行参数优化、主策略、基准和分段评估。
- 写出所有结果文件并打印输出目录、最优参数和样本外核心指标。

## 测试策略

新增测试使用合成 OHLCV 数据和 mock provider，不依赖网络：

- Alpaca 复用测试：CLI/provider 路径调用现有 `AlpacaProvider` 或其 mock，不接受其他数据源。
- 数据清洗测试：UTC timestamp、重复 K 线、RTH 过滤、日线重采样、缺失 K 线诊断。
- 信号测试：BandWidth 低分位后上轨突破触发多头，下轨跌破触发空头或 rejected short signal。
- 成交量测试：成交量不足时不入场；winsorize 开启时异常量不污染均量。
- 风控测试：中轨失败退出、ATR trailing stop、最大持仓天数。
- 优化测试：只用训练/验证选择参数，样本外测试不参与排序；低交易次数/高回撤组合被过滤。
- 基准测试：buy-and-hold、无成交量、无 BandWidth、Donchian/均线突破均产生可比指标。
- 输出测试：`metadata.json`、`best_params.json`、`split_metrics.csv`、`segment_metrics.csv`、`trades.csv`、`signals.csv`、`report.md` 存在且字段完整。
- 回归测试：现有缠论 pipeline 测试保持通过，证明 Backtrader 路径没有混入缠论实现。

## 架构影响

本次变更会影响架构文档，因为新增：

- Backtrader 外部依赖和独立回测路径。
- Alpaca 数据缓存/读取到 Backtrader 策略的明确数据流。
- 参数优化、基准对比和报告输出约定。
- 新 CLI 命令、新配置文件和新的结果目录结构。

实现完成后必须更新 `docs/architecture.md`，说明缠论路径和 Backtrader 路径的模块边界、数据流、成本模型、样本划分、输出文件和风险假设。

## 风险与假设

- Backtrader 当前未安装在现有环境中，需要加入项目依赖并更新 lock 文件；若无网络，依赖同步需要用户允许。
- Alpaca API 访问依赖环境变量和网络，测试必须通过 mock 或缓存文件避免外部依赖。
- Alpaca 的数据复权口径由 provider 返回结果决定；本系统记录配置和元信息，但不重新计算拆股复权。
- 做空能力在离线 Backtrader 中可模拟，但真实 Alpaca 账户是否可卖空取决于账户类型、资产可借和权限；报告需区分模拟做空与真实可执行性。
- `2024-2026` 段在当前日期 `2026-06-29` 尚未自然完整，真实回测只覆盖输入文件中已有数据。
- TSLA 单标的研究存在强 regime 依赖，策略可能在震荡假突破、跳空和极端事件中失效；报告需要如实呈现这些状态。
