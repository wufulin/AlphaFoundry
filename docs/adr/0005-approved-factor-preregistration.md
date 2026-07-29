# ADR 0005：已批准因子的确定性实现与预注册

- 状态：Accepted
- 日期：2026-07-29

## 背景

阶段四的受治理 LLM Loop 产生并锁定了批次
`5704a63b9986105e9c302274`。用户明确指示进入下一阶段，因此三张最终卡片
`hyp_volatility_state`、`hyp_momentum_persistence` 和
`hyp_drawdown_state` 获准进入确定性实现。

这一批准不等于授权回测。若在看到开发期结果后再决定窗口、方向、阈值、候选组合
或统计协议，仍会产生研究者自由度和 response shopping。阶段五必须先冻结实现与
候选家族，再由后续独立阶段执行开发期研究。

## 决策

### 阶段边界

阶段五只完成以下工作：

- 将三张批准卡片翻译为代码拥有的确定性计算和策略语义。
- 绑定 Stage 4 正式批次、版本化首次登记快照和实现源码 SHA256。
- 固定新候选家族、共同 warmup 和多重检验协议。
- 把首次登记写入项目内唯一的追加式预注册账本。

阶段五不读取市场数据，不导入或调用 Backtrader runner，不运行开发期或留出集
回测。清单固定记录 `backtest_authorized=false`、
`development_backtest_authorized=false`、`holdout_access_authorized=false`、
`market_data_accessed=false` 和 `statistical_budget_consumed=false`。

### 确定性因子

所有因子在交易日 `t` 只能使用 `close[t-1]` 及更早数据。

#### 波动率状态仓位

- 计算滞后日对数收益的 20 日和 60 日年化标准差。
- 仓位倍率为 `60日波动率 / 20日波动率`，限制在 `[0.5, 1.0]`。
- 倍率只降低风险，不增加基线杠杆。

20 日与 60 日分别代表约一个月和一个季度；相对比率避免为 TSLA 另选绝对波动率
目标，降低资产特定调参空间。

#### 动量持续性确认

- 计算截至 `t-1` 的 20 日与 60 日收益。
- 两个收益都为正才确认多头，两者都为负才确认空头。
- 符号不一致时拒绝该候选的入场。

该实现测试跨时间尺度的一致方向，而不是继续调整布林参数。

#### 回撤状态门控

- 用 `close[t-1]` 相对过去 252 日滞后峰值计算回撤。
- 回撤低于 `-20%` 时阻止新的多头突破。
- 空头不受此长向门控影响。

252 日与 20% 分别对应年度观察窗和常用深度回撤边界。阶段五只注册这一方向，
不同时测试“只做深度回撤反弹”等反向变体。

### 共同样本

最长因子需要 252 个历史收盘，因此所有四个候选都使用
`all_approved_factors_ready`，从第 253 根 bar 起进入可比样本。因子状态必须先按完整
时间顺序因果计算，再划分 train、validation、test 和 forward；不能让各 split
独立 warmup，也不能让基线获得更长样本。

### 候选家族

新家族固定为四个候选：

- `baseline`
- `volatility_state_sizing`
- `momentum_persistence_confirmation`
- `drawdown_state_gate`

三个非控制候选各对应一张批准卡片，每个假设只有一个实现。阶段五不注册双因子、
三因子、交互项或参数变体。

### 统计预算

- 选择数据：`train`、`validation`
- 锁定留出集：`test`、`forward`
- 三个非控制候选分别与共同基线进行配对移动区块 bootstrap
- bootstrap samples：`2000`
- block size：`20`
- seed：`20260729`
- familywise alpha：`0.10`
- multiplicity：`Holm-Bonferroni`

本阶段只预留该预算，并未消耗。下一阶段如果获准执行，必须精确运行全部四个候选，
不能增加、删除或组合候选。

### 防止预注册漂移

预注册 ID 同时绑定：

- Stage 4 批次及其版本化首次正式登记快照的稳定字段
- 实现源码 SHA256 和结构化实现规范指纹
- 四候选家族指纹
- 完整统计协议指纹
- 阶段一冻结参数和 Stage 3 配置指纹

脱敏 Stage 3/4 来源快照随代码版本交付，干净检出可以精确重放。CLI 和公开 Python API 不接受替代批次或替代账本路径。同一来源批次的精确重放记为
replication；不同预注册会被拒绝。

## 首轮结果

- Preregistration ID：`0a11f56e9da51d3b9d740594`
- Implementation source SHA256：
  `11f8ebb14b416f763c8a0ae817223207e9ed5cc23ef2f88ab2df7726fec9d94e`
- Implementation spec fingerprint：
  `5bdedee200cc45af7354b780158cd7bd6b601059487a8a37aa2f931425dd65ba`
- Candidate set fingerprint：
  `dbeade2a417666d8aa2c9f2be71e5cc9f5ac3950d6e64299f6e4265409e75828`
- Protocol fingerprint：
  `f1eecc83a26c1a03c6717c2701eec3fa308e8f179617fa65cf2e1025f0be24dd`

真实预注册清单保存在
`docs/research/tsla_stage5_factor_preregistration.json`。相同输入的第二次登记被标记为
replication，没有再次消耗预注册预算。

## 后果

阶段五仍不提供策略收益、超额收益或可交易结论。下一阶段需要新的明确指令，才能：

1. 将预注册因子状态接入独立的开发期 runner。
2. 精确运行四候选家族并消耗一次统计预算。
3. 只根据 train 和 validation 完成排名、门槛与 Holm 校正。
4. 在开发期赢家完全冻结前继续阻止 test 和 forward。

缠论、普通布林和 Stage 3 实验入口保持不变。
