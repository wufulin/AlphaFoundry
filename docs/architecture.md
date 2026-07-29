# ChanBack 回测系统架构

## 变更概览

本仓库包含两条相互独立的 TSLA 研究路径：

- 缠论路径：覆盖数据读取、RTH 过滤、多周期重采样、缠论结构识别、未来函数审计、策略信号、自写事件驱动撮合、指标、报告、monkey 基准与 walk-forward 验证。
- Backtrader 布林带路径：基于 Alpaca Markets 数据和 Backtrader，执行 `BandWidth 低分位 + 上/下轨突破 + 成交量确认` 策略研究，包含参数优化、受控因子实验、研究治理账本、多重检验、样本内/验证/样本外/前推划分、基准对比和可复现报告。

## 模块边界

- `chanback.data`: 标准化 bar schema、交易日历过滤、按交易日重采样、provider 适配。
- `chanback.chanlun`: 包含处理、分型、笔、中枢、MACD 背驰、多周期视图与审计。
- `chanback.strategy`: 把 `visible_at(ts)` 的结构快照翻译成带 evidence 的信号。
- `chanback.backtest`: 事件驱动撮合、交易记录、指标、monkey permutation、walk-forward 与总裁决。
- `chanback.backtrader_bollinger`: 独立 Backtrader 布林带研究包，包含数据准备、策略、runner、指标、参数优化、受控因子实验、研究治理和报告输出。
- `chanback.reporting`: 输出 Plotly HTML 报告。
- `chanback.pipeline` / `chanback.cli`: 串联 load -> RTH -> resample -> multiframe -> signals -> audit -> engine -> metrics -> report。

## Backtrader TSLA 布林带研究路径

### 变更

新增 `chanback.backtrader_bollinger`，作为独立于缠论 pipeline 的 Backtrader 研究流水线。入口命令是 `chanback run-backtrader-bollinger`，配置文件是 `configs/tsla_backtrader_bollinger.yml`。

### 数据流

```mermaid
flowchart LR
  A["AlpacaProvider or Alpaca cache"] --> B["normalize_bars"]
  B --> C["filter_regular_hours"]
  C --> D["resample_daily or resample_ohlcv"]
  D --> E["Backtrader PandasData"]
  E --> F["BollingerBandwidthStrategy"]
  F --> G["development-only parameter evaluation"]
  G --> H["hard gates and robust Pareto ranking"]
  H --> I["freeze selected parameters"]
  I --> J["test, forward, ablations, and cost stress"]
  J --> K["write_research_outputs"]
```

阶段二因子实验使用独立入口，不重新运行参数搜索：

```mermaid
flowchart LR
  A["Frozen stage-one parameters"] --> B["Static factor profile IDs"]
  B --> C["Whitelist validation"]
  C --> D["Train and validation evaluation"]
  D --> E["Hard gates and robust ranking"]
  E --> F["Incremental promotion gate"]
  F --> G["Freeze selected profile or baseline"]
  G --> H["Reveal selected and baseline holdouts"]
  H --> I["write_factor_outputs"]
```

实际调用链：

1. `src/chanback/cli.py` 的 `run_backtrader_bollinger_cmd` 读取配置、加载或拉取数据、准备 K 线、运行研究 pipeline，并写出报告。
2. `src/chanback/backtrader_bollinger/data.py` 的 `load_or_fetch_bars` 复用 `CsvProvider` / `AlpacaProvider`，`prepare_backtrader_bars` 统一 UTC 时间戳、RTH 过滤、日线或目标周期重采样和数据质量诊断；缓存 CSV/Parquet 的 `start` / `end` 过滤在 `CsvProvider` 内统一转成 UTC 时间戳后比较。
3. `src/chanback/backtrader_bollinger/strategy.py` 的 `BollingerBandwidthStrategy` 计算布林轨、BandWidth、成交量确认、ATR 止损/移动止损、风险预算仓位和出入场信号；信号仅基于已完成 K 线收盘确认。
4. `src/chanback/backtrader_bollinger/metrics.py` 对齐策略与 TSLA 日收益，除绝对收益指标外，还计算满仓主动 Information Ratio、市场 beta、beta 调整年化 alpha、beta 调整 Information Ratio 和波动率匹配超额收益，从而把信号质量与仓位大小分开观察。
5. `src/chanback/backtrader_bollinger/optimize.py` 的 `run_optimization` 只用训练集和验证集构造开发期指标；先执行回撤、交易数、换手等硬门槛，再对跨开发折 IR、alpha、波动率匹配超额收益、回撤、换手和稳定性做无量纲百分位排名，并从非支配 Pareto 候选中选择参数。没有候选通过门槛时明确失败，不降级选择失败候选。
6. 参数冻结后，`run_optimization` 才运行测试集、前推观察集和 `2/5/10 bps` 等配置化滑点压力场景。`test` 与 `forward` 指标不会进入参数排名。
7. `src/chanback/backtrader_bollinger/runner.py` 的 `run_research_pipeline` 汇总主策略、buy-and-hold、无成交量、无 BandWidth、long-only 和 Donchian 基准；策略消融基准统一从同一组已选参数派生，只改变被消融的维度。
8. `src/chanback/backtrader_bollinger/report.py` 的 `write_research_outputs` 写出 metadata、数据质量、最优参数及其选择摘要、优化结果、参数敏感性、成本敏感性、split/segment/benchmark 指标、权益、回撤、交易、信号和 `report.md`；最终结论同时检查 test 与 forward 分段的 beta 调整 Information Ratio、年化 alpha 和波动率匹配超额收益，避免只选择对策略有利的风险口径。

### 阶段二：受控因子实验

`chanback run-backtrader-bollinger-factors` 与参数优化入口分离。`factor_experiments.base_params` 固定阶段一选择的参数，`factors.py` 只暴露静态 profile ID；配置无法注入公式或额外策略字段。

`factor_experiment.py` 先在 train/validation 上运行白名单候选，沿用阶段一硬门槛和稳健排名，再执行相对基线的增量晋级门槛。只有最终选择和预注册基线会在选择冻结后运行 test/forward，所有候选不会批量读取留出集。阶段二不调用 LLM；未来 LLM 接口只能推荐既有 profile ID。

首批结构因子覆盖：

- 方向：`long_only`、仅为空头启用慢速 SMA 方向过滤。
- 趋势：多空均要求价格与慢速 SMA 斜率同向。
- 成交量：关闭确认、近期成交量 z-score 大于 `0` 或 `0.5`。

实验输出包括 `factor_library.json`、`best_factor_profile.json`、开发集候选表、最终选择与基线的分段指标、增量指标、成本压力、权益、交易、信号和报告。相关决策见 `docs/adr/0002-controlled-factor-whitelist.md`。

### 阶段三：研究治理与多重检验

`governance.py` 固化 `stage3-v1` 协议：7 个候选、5 个非基线假设、每个假设最多 2 个变体、2,000 次 20 日移动区块 bootstrap，以及家族错误率 `0.10` 的 Holm-Bonferroni 校正。profile 通过假设 ID 与行为指纹去重，预算和统计参数不能由 YAML 放宽。

```mermaid
flowchart LR
  A["Development data fingerprint"] --> B["Lock candidate family in JSONL ledger"]
  B --> C["Run train and validation candidates"]
  C --> D["Robust rank and incremental gates"]
  C --> E["Paired moving-block bootstrap"]
  E --> F["Holm familywise correction"]
  D --> G["Joint promotion decision"]
  F --> G
  G --> H["Freeze winner or revert baseline"]
  H --> I["Reveal selected and baseline holdouts"]
  I --> J["Append redacted completion event"]
```

`governed_experiment.py` 在留出集运行前完成稳健门槛和多重检验。`volume_zscore_05` 在真实缓存上仍赢得稳健排名，但 Holm 校正后 p 值为 `1.0`，因此回退基线。

CLI 的 `--ledger` 指向追加式 JSONL 账本。第一次登记消耗并锁定预算；相同实验重跑记为 replication；同一开发数据下修改候选、配置或协议会失败。账本完成事件不保存 test/forward 收益，未来 LLM 可读取该脱敏控制面而不能接触留出集。决策见 `docs/adr/0003-factor-research-governance.md`。

### 阶段四：LLM 假设发现与自我反思

`hypothesis_discovery.py` 是独立的提案控制面，只依赖阶段三账本读取函数，不导入行情、策略、优化器或 Backtrader runner。`stage4-v2` 只读取版本化的阶段三脱敏台账快照，并对注册、完成事件执行精确 schema 校验；CLI 和公开 Python API 都不能替换来源或发现账本。模块把正式事件压缩成脱敏上下文，并注册六类只能使用滞后 OHLC 的因子原语。

```mermaid
flowchart LR
  A["Redacted stage-three ledger"] --> B["Sanitized context fingerprint"]
  B --> C["LLM proposal pass"]
  C --> D["Deterministic card validation"]
  D --> E["LLM reflection pass"]
  E --> F["Deterministic review validation"]
  F --> G["Append-only hypothesis ledger"]
  G --> H["Pending human review"]
  H -. "Not authorized" .-> I["Backtest execution"]
```

proposal pass 必须输出五张使用不同原语的结构化卡片；reflection pass 必须逐卡保留、修订或拒绝，最终留下两到四张。LLM 只能提交注册的 primitive、role、direction、horizon、thesis、mechanism、falsification 和 issue 代码；解释文本由代码内原语库解析，响应 schema 没有自由叙事入口。修订不能更换 card ID 和 primitive ID。

同一上下文只允许一个发现批次。完全相同的重跑记为 replication；换一组回答会被视为 response shopping 并拒绝。批次构建和账本登记都会重读固定阶段三账本，并重新计算上下文、协议、提案、反思及 batch ID 指纹；批次中的上下文必须与正式来源逐字一致。阶段四输出只供人工审批，不运行策略、不消耗新的统计搜索预算，也不生成超额收益结论。真实首轮提案、反思和批次保存在 `docs/research/tsla_stage4_llm_*.json`，决策见 `docs/adr/0004-llm-hypothesis-discovery.md`。

### 阶段五：确定性因子实现与预注册

`approved_factors.py` 是纯因子状态层，只接受 `ts + close`，不导入策略、runner
或数据 provider。三个实现都先 `shift(1)`，因此交易日 `t` 的状态只依赖
`t-1` 及更早数据。`factor_preregistration.py` 负责绑定正式 Stage 4 批次、
版本化首次登记快照、实现源码 SHA256、结构化规范、候选家族和统计协议。

```mermaid
flowchart LR
  A["Canonical Stage 4 batch and ledger"] --> B["Exact source validation"]
  B --> C["Deterministic lagged implementations"]
  C --> D["Source and specification fingerprints"]
  D --> E["Baseline plus three single-factor candidates"]
  E --> F["Holm family and common warmup lock"]
  F --> G["Append-only preregistration ledger"]
  G --> H["Development runner not authorized"]
```

波动率候选使用滞后 20/60 日实现波动率比率并把仓位倍率限制在 `0.5-1.0`；
动量候选要求滞后 20/60 日收益同号；回撤候选在相对滞后 252 日峰值低于
`-20%` 时阻止新多头。四候选统一使用 `all_approved_factors_ready`，从第
253 根 bar 起进入可比样本。因子状态必须先在完整时间顺序上因果计算，再切分
train、validation、test 和 forward。

阶段五只预留三个非控制假设的 Holm 预算，不读取行情、不运行 Backtrader、
不访问留出集，也不产生收益结论。版本化 Stage 3/4 来源快照和真实清单均保存在 `docs/research/`，因此干净检出
也能精确重放。决策见
`docs/adr/0005-approved-factor-preregistration.md`。

### 阶段六：批准家族的开发期执行

`approved_factor_strategy.py` 和 `approved_factor_development.py` 构成新的
开发期执行边界，不修改已有策略或 Stage 3 runner。数据获取命令只请求
`2015-01-01 <= ts < 2022-01-01` 的 Alpaca split-adjusted 日线；正式 runner
只接受 row-group 时间统计全部落在该范围、且每组 symbol 统计无空值并满足
`min=max=TSLA` 的 Parquet。时间越界或混合标的都会在读取 OHLCV 前失败。

Stage 6 自己拥有 feed、佣金和结果类型，不导入旧 runner。策略适配继承冻结
baseline 的布林策略基类；基类及所有因子、指标、排名、统计、配置、provider、
CLI 和依赖锁文件都进入执行 SHA，运行时依赖漂移必然改变 experiment ID。

```mermaid
flowchart LR
  A["Stage 5 manifest and ledger snapshot"] --> B["Exact source validation"]
  C["Development-only Parquet metadata"] --> D["Reject any row group outside boundary"]
  D --> E["Verify prior development fingerprint"]
  B --> F["Register fixed 4-candidate family"]
  E --> F
  F --> G["Compute all lagged factors on full development chronology"]
  G --> H["Train: common eligibility start"]
  G --> I["Validation: train history warmup, 2020 trade start"]
  H --> J["4 x 2 Backtrader runs"]
  I --> J
  J --> K["Robust ranking and incremental gates"]
  J --> L["Paired block bootstrap and Holm correction"]
  K --> M["Freeze candidate or baseline"]
  L --> M
  M --> N["Development-only result snapshot"]
  M -. "Still locked" .-> O["Test and forward"]
```

共同资格不仅限制入场，也限制权益、指标和 bootstrap 的样本起点。train 首个
资格日是 `2017-01-03`；validation 携带此前历史，但所有交易、权益和信号输出
从 2020 分段开始。四候选共享完全相同的窗口。

`run-backtrader-approved-factor-development` 没有 provider、symbol、start、
end 或 ledger 覆盖参数。Stage 6 清单绑定 Stage 5 预注册、开发数据指纹、
候选指纹、冻结配置、统计协议和执行源码哈希。首次登记消费一次预算；精确重放
为 replication；有限 reason code 的追加式失效事件才能开启不消费新预算的
工程 correction。

真实开发期结果中，`drawdown_state_gate` 赢得稳健排名，但它的 train 最差
IR/alpha 低于 baseline，三个候选的 Holm adjusted p-value 均为 `1.0`，因此
冻结 baseline。没有加载或输出 test/forward。决策见
`docs/adr/0006-approved-factor-development.md`。

Stage 6 默认输出目录是
`outputs/tsla_approved_factor_development_stage6`，核心文件包括：

- `experiment_manifest.json`
- `candidate_family.json`
- `development_result_snapshot.json`
- `development_results.csv`
- `split_metrics.csv`
- `multiplicity_results.csv`
- `factor_readiness.json`
- `selected_candidate.json`
- `selected_equity_curve.csv`
- `selected_trades.csv`
- `selected_signals.csv`
- `development_ledger_event.json`
- `data_metadata.json`
- `report.md`

### 数据与执行约束

- 数据来源限定为 Alpaca Markets 或已缓存的 Alpaca CSV/Parquet；不引入 yfinance、akshare、tushare 等其他数据源。
- 默认输入周期为 Alpaca `1Min`，默认研究周期为 `1D`；RTH 过滤使用 `exchange-calendars` 的 XNYS 日历。
- `AlpacaProvider` 支持 `timeframe` 和 `adjustment`，默认 `1Min` 和 `split`，用于记录拆股复权口径。
- 报告必须记录 symbol、时间范围、K 线周期、数据来源、缓存路径、复权方式、RTH 过滤、成本和滑点。
- 做空在离线 Backtrader 中可模拟；若配置禁用做空，下轨跌破记录 rejected short signal 或退出多头。

### Backtrader 输出

`run-backtrader-bollinger` 默认输出目录为 `outputs/tsla_backtrader_bollinger`。核心文件包括：

- `metadata.json`
- `data_quality.csv`
- `best_params.json`
- `optimization_results.csv`
- `sensitivity.csv`
- `cost_sensitivity.csv`
- `split_metrics.csv`
- `segment_metrics.csv`
- `benchmark_metrics.csv`
- `equity_curve.csv`
- `drawdown_curve.csv`
- `trades.csv`
- `signals.csv`
- `report.md`

`run-backtrader-bollinger-factors` 默认输出目录为 `outputs/tsla_backtrader_bollinger_factors`，核心文件包括：

- `experiment_manifest.json`
- `search_budget.json`
- `ledger_event.json`
- `factor_library.json`
- `best_factor_profile.json`
- `factor_development_results.csv`
- `multiplicity_results.csv`
- `selected_split_metrics.csv`
- `baseline_split_metrics.csv`
- `incremental_split_metrics.csv`
- `cost_sensitivity.csv`
- `equity_curve.csv`
- `trades.csv`
- `signals.csv`
- `report.md`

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
- Stage 6 使用真实 Alpaca 开发期缓存验证工程行为和开发期选择，但 baseline 冻结不构成 TSLA 实盘收益承诺；test/forward 仍没有新结论。
- beta 调整指标使用零无风险利率和线性单因子近似，适合分离低仓位与方向暴露。移动区块 bootstrap 与 Holm 校正控制当前候选家族的开发期多重比较，但不能替代市场状态因子、假设选择偏差修正和真正未观察的纸面交易锁箱。
- `2022-2026` 的历史结果已经被研究过程观察，只能作为历史稳健性证据，不能重新声明为全新的未触碰样本外数据。
- Alpaca API 访问需要 `APCA_API_KEY_ID` 和 `APCA_API_SECRET_KEY`；离线复现应使用已缓存的 Alpaca 文件。
- Backtrader 离线做空不等同于真实 Alpaca 账户可卖空，真实可执行性取决于账户类型、可借券和权限。

## 证据

- 配置: `pyproject.toml`, `configs/tsla_chanlun.yml`, `configs/tsla_daily.yml`, `configs/tsla_backtrader_bollinger.yml`
- 缠论核心代码: `src/chanback/data/*`, `src/chanback/chanlun/*`, `src/chanback/strategy/chanlun_strategy.py`, `src/chanback/backtest/*`, `src/chanback/pipeline.py`
- Backtrader 核心代码: `src/chanback/backtrader_bollinger/*`, `src/chanback/cli.py`
- 评估决策: `docs/adr/0001-beta-adjusted-development-ranking.md`, `docs/adr/0002-controlled-factor-whitelist.md`, `docs/adr/0003-factor-research-governance.md`, `docs/adr/0004-llm-hypothesis-discovery.md`, `docs/adr/0005-approved-factor-preregistration.md`, `docs/adr/0006-approved-factor-development.md`
- 测试: `tests/data`, `tests/chanlun`, `tests/strategy`, `tests/backtest`, `tests/test_pipeline.py`, `tests/backtrader_bollinger`
