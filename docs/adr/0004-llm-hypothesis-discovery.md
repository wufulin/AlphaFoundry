# ADR 0004：LLM 只负责结构化因子假设与自我反思

- 状态：Accepted
- 日期：2026-07-28

## 背景

阶段三证明 `volume_zscore_05` 虽然赢得开发期稳健排名，但没有通过预注册的 Holm 多重检验门槛。原研究家族预算已经耗尽，不能继续增加阈值、变体或组合来追逐更好的历史结果。

下一阶段需要利用 LLM 的语义推理能力挖掘新的结构性因子，同时避免把 LLM 变成无边界的参数搜索器或回测执行器。LLM 不能接触历史留出集指标，也不能用多次生成结果进行 response shopping。

## 决策

### 阶段边界

阶段四使用 `stage4-v2`，只进行假设发现，不执行 Backtrader：

- 输入只有版本化 Stage 3 台账快照中的脱敏开发期结论；事件必须匹配精确 schema。
- 不输入市场行情、test/forward 指标、交易明细或完整回测报告。
- 不允许修改阶段一冻结的布林参数。
- 不允许任意公式、数字参数或阈值。
- 输出状态固定为 `pending_human_review`。
- 输出固定记录 `backtest_authorized=false`、`statistical_budget_consumed=false` 和 `holdout_accessed=false`。

这些权限位和上下文指纹会在批次构建及账本登记时重新校验。校验器会重读版本化 Stage 3 正式快照，并要求批次上下文逐字一致；CLI 和公开 Python API 都不接受替代来源或替代发现账本路径。

### 注册因子原语

LLM 只能从代码注册的、可由滞后 OHLC 数据实现的原语中选择：

- `realized_volatility_regime`
- `true_range_expansion`
- `momentum_persistence`
- `trend_strength_state`
- `overnight_gap_state`
- `drawdown_state`

原语定义允许的角色、方向范围、周期桶、所需数据列，以及 thesis、mechanism、falsification 代码。LLM 只能选择这些注册代码；因果机制和可证伪条件的解释文本由代码拥有。未来的数值实现仍需由确定性代码另行注册。

### 两轮 Loop Engineering

第一轮是 proposal pass：

- 必须提交恰好五张假设卡。
- 五张卡必须使用不同的注册原语。
- 每张卡只能包含注册的 thesis、mechanism 和 falsification 代码。

第二轮是 reflection pass：

- 必须逐卡给出 `retain`、`revise` 或 `reject`。
- 检查重复、不可证伪、数据不可得、前视风险、隐含调参、弱机制和作用域重叠。
- 修订不能更换 card ID 或 primitive ID。
- 最终保留两到四张卡，因此反思必须实际淘汰至少一张初始提案。

两轮 JSON 都由确定性精确 schema 校验。响应不存在自由叙事字段，额外字段、未注册代码、公式、数字参数和阈值都无法进入批次。

### 防止生成结果择优

阶段四使用项目内唯一固定的追加式假设账本 `outputs/research_ledger/backtrader_factor_hypotheses.jsonl`。调用者不能通过 CLI 或公开 API 换一个空账本重新选择答案。批次 ID 由以下内容确定：

- 完整阶段四协议指纹
- 脱敏上下文指纹
- proposal 指纹
- reflection 指纹

同一上下文第一次登记消耗一次发现批次预算；完全相同的重跑记为 replication。相同上下文下换一组 LLM 回答会被视为 response shopping 并拒绝，不能反复生成直到得到更“好看”的卡片。

## 首轮结果

当前 Codex 会话按正式 prompt 完成了一轮 proposal 与 reflection：

- Batch ID：`5704a63b9986105e9c302274`
- Context fingerprint：`2e7cca2a2e72d93915f36db7ba1b2296286f977ba8893083b5b68ca3e550f8c9`
- 保留 `hyp_volatility_state`
- 保留 `hyp_momentum_persistence`
- 保留 `hyp_drawdown_state`
- 拒绝 `hyp_range_expansion`，因为与现有突破和风险机制重叠
- 拒绝 `hyp_trend_strength`，因为重复既有趋势门控并与动量提案重叠

相同输入第二次登记被记为 replication，没有再次消耗发现批次预算。可重放的原始提案、反思和最终批次分别保存在 `docs/research/tsla_stage4_llm_proposal.json`、`docs/research/tsla_stage4_llm_reflection.json` 和 `docs/research/tsla_stage4_llm_batch.json`。该结果只代表假设层面的语义筛选，尚未获得人工回测授权。

## 后果

阶段四产物仍不是可交易策略，也不能支持超额收益结论。人工审批通过后，下一阶段才可以：

1. 为获批假设定义确定性的无前视实现。
2. 锁定一个新的候选家族与多重检验预算。
3. 只在开发集运行并完成选择。
4. 在候选锁定后才访问历史留出集。

缠论策略、普通布林回测和阶段三受治理因子实验保持原入口，不依赖阶段四模块。
