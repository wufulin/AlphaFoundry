# ADR 0006：已批准因子的开发期执行与赢家冻结

- 状态：Accepted
- 日期：2026-07-29

## 背景

Stage 5 已用预注册 ID `0a11f56e9da51d3b9d740594` 冻结 baseline
与三个单因子候选、因果时序、共同 warmup、候选预算和 Holm 协议。用户明确
指示进入下一阶段，因此 Stage 6 获准消费一次开发期统计预算，但授权范围只包括
train `2015-2019` 与 validation `2020-2021`。

Stage 6 的目标不是继续优化布林参数，也不是让 LLM 根据回测结果生成新公式。
它只执行已批准家族，完成开发期排名和增量检验，并在任何留出集访问前冻结赢家。

## 决策

### 独立执行路径

新增两个模块，不修改原缠论、普通布林或 Stage 3 runner：

- `approved_factor_strategy.py`：独立 Backtrader feed 与策略适配。
  该模块同时拥有结果类型和佣金模型，不导入旧 runner。
- `approved_factor_development.py`：固定数据门、清单、账本、四候选执行、
  Holm 检验、报告和确定性结果快照。

为了保持冻结 baseline 的交易语义，策略适配继承
`BollingerBandwidthStrategy`；执行指纹因此覆盖该基类、因子、指标、排名、
统计、配置、provider、CLI、`pyproject.toml` 与 `uv.lock`。任一运行依赖变化
都会生成不同 experiment ID，不能被记为同一实验的 replication。

数据获取与实验执行也使用不同 CLI：

- `fetch-backtrader-approved-factor-development-data`
- `run-backtrader-approved-factor-development`

执行命令没有 symbol、provider、start、end 或 ledger 覆盖参数。symbol 固定为
TSLA，数据固定为 Alpaca split-adjusted `1Day`，账本固定为项目内追加式路径。

### 物理数据边界

正式 runner 只接受 Parquet。读取任何值以前，先检查每个 row group 的 `ts`
统计；只要最小值早于 `2015-01-01`、最大值达到或晚于 `2022-01-01`，或统计
缺失，就拒绝整个文件。相同的 metadata gate 要求每个 row group 的 symbol
统计无空值且 `min=max=TSLA`，混合标的会在读取 OHLCV 前被拒绝。加载后再次
检查：

- 只存在 TSLA。
- 每个交易日最多一根 bar。
- OHLCV 有限且结构有效。
- train 与 validation 都有足够覆盖。
- `holdout_rows_loaded=0`。

本轮 Alpaca 数据共 1511 根。注册区间从 2015 开始，但供应商实际首根是
`2016-01-04`；train 有 1006 根，validation 有 505 根。开发数据指纹为
`2482eded4a8046ae2805d926a8091c0fa93f05abc9d1f522ca57424f0a52dd3b`，
与 Stage 3/4 正式研究谱系完全一致。

### 因果 warmup 与 split 执行

因子状态先在完整开发期顺序上计算，再创建两个执行视图：

- train：只携带 `< 2020-01-01` 的历史，交易与指标从共同资格日开始。
- validation：携带 train 历史用于指标和因子 warmup，但不允许 2020 年前交易、
  记账或输出信号。

最长 252 日因子使 train 首个共同资格日为 `2017-01-03`。validation 的首根
`2020-01-02` 已具备此前历史，因此从 validation 首根开始可比。权益、指标和
bootstrap 都使用同一共同资格窗口，不把 warmup 期的全现金零收益加入样本。

工程验证首跑曾把 train warmup 全现金窗口纳入指标。工作账本保留该完成事件，
随后追加 `common_eligibility_metric_window` 失效事件；修正版登记为 correction，
没有再次消费预算。正式结果只使用修正后的共同窗口。

### 候选与统计协议

Stage 6 精确运行 `4 × 2` 次 Backtrader：

- `baseline`
- `volatility_state_sizing`
- `momentum_persistence_confirmation`
- `drawdown_state_gate`

不存在组合、交互项、阈值变体或配置搜索。三个非控制候选分别与 baseline
进行 2000 次、20 日区块、seed `20260729` 的配对 moving-block bootstrap，
然后对三项检验执行 familywise alpha `0.10` 的 Holm-Bonferroni 校正。

稳健排名赢家还必须同时优于 baseline 的 selection score、开发期中位与最差
beta-adjusted IR、最差 annualized alpha、最差 volatility-matched excess
return，并通过 Holm 门槛；任一失败都回退 baseline。

### 追加式账本

第一次登记记录 `statistical_budget_consumed=true`。相同实验重放为
replication，不重复消费预算。同一来源和开发数据的不同实验默认冲突；只有
已有完成事件被代码拥有的有限 reason code 明确失效后，才允许 correction，
且 correction 记录原 experiment ID 并保持预算已消费状态。

每个事件都固定记录 `market_data_scope=development_only`、
`holdout_accessed=false` 和 `llm_used=false`。失败事件同样不允许把持仓期访问
标成未知。

## 正式开发期结果

- Experiment ID：`0cd38b8df21ed940bda00cd4`
- Rank winner：`drawdown_state_gate`
- Frozen selection：`baseline`
- Promoted：`false`
- 三个 Holm adjusted p-value：均为 `1.0`
- Bootstrap observation count：`1259`
- Holdout rows loaded：`0`
- Holdout metrics emitted：`false`

`drawdown_state_gate` 在 validation 的 beta-adjusted IR 为 `1.4423`，高于
baseline 的 `1.1893`，但它在 train 的 IR 只有 `0.4272`，低于 baseline 的
`0.5613`；train annualized alpha `0.0118` 也低于 baseline 的 `0.0201`。
其相对 baseline 的平均日收益增量为负，Holm adjusted p-value 为 `1.0`。

波动率仓位候选和动量确认候选的平均日收益增量同样为负，三个候选都没有拒绝
增量收益零假设。因此 Stage 6 冻结 baseline，不声称新因子提高了超额收益。

确定性结果快照保存在
`docs/research/tsla_stage6_development_result.json`。它只包含 train/validation
指标、检验结果、因子资格摘要和选择结论，不包含行情、test 或 forward 结果。

## 后果

Stage 6 已完成开发期家族的一次受治理检验。后续 LLM 可以基于脱敏结论反思
“为什么三个机制没有形成稳健增量”，但不能据此在同一预算内改因子再跑。

任何 test `2022-2023` 或 forward `2024-2026` 访问都需要新的明确阶段指令、
独立清单与只运行 frozen baseline 的留出集 runner。当前实现和输出不提供该入口。
