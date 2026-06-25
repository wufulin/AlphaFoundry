# 缠论 TSLA 第一阶段回测系统 Implementation Plan v2（修订版）

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:subagent-driven-development 或 superpowers:executing-plans。Steps 用 `- [ ]` 跟踪。
>
> **vs v1 的关系**：本版修复 v1 审核（见 `2026-06-23-chanlun-tsla-backtest-plan.md` 审核）发现的 5 个致命（F1–F5）+ 8 个严重（S1–S8）+ 10 个中等问题。**Part 1 给重构后的 13 个 Task（结构 + 关键设计 + 验收）；Part 2 给致命/严重问题的完整代码骨架。** 执行时先按 Part 1 顺序推进，遇到致命模块直接引用 Part 2 的实现。

---

## 策略定义与诚实化边界（v2.1 增补 · 架构根，与其余 Part 冲突时以本节为准）

> 2026-06-23 审核后增补。此前文档隐含"严格日内（15:58 强平）"假设，与 15m 中枢（需半日才成型）内在矛盾。现显式定义策略，并据此修订 engine 时间退出（§F1）、成本口径（§F1/configs）与基准（§F2）。

**策略定义**

| 维度 | 定义 |
|---|---|
| 持仓周期 | **N 天短线（跨日）**；`chanlun.max_holding_days` 配置（默认 3，**属冻结参数**，见 Part 3） |
| 方向决策 | **15m 定方向**：uptrend 可开多；range 仅允许二买（下沿/背驰确认）；downtrend 空仓观望 |
| 入场触发 | **1m/5m 等回踩**：三买（突破 zg 后回抽不破）/ 二买（背驰底分型 + 背驰） |
| 方向 | **纯多头**，不借券、不做空 |
| 资金 | 自有资金，**无杠杆、无融资**（`max_shares_by_cash` 为硬约束） |
| 忽略的成本 | 隔夜利息 / 融资（自有资金 = 0，不建模） |
| **不忽略** | **隔夜 gap 止损穿透滑点**——这是成交价真实性，不是成本；engine 必须建模 `costs.gap_slip_bps` |

**F0 诚实化边界声明**

- 第 5 行"修复 v1 审核（见 `2026-06-23-chanlun-tsla-backtest-plan.md` 审核）"为**自指**。核实结论：当前仓库零提交、无 remote、仅本文档 untracked，**不存在独立的 v1 文档或 v1 审核记录**，git 历史亦无对应物。故 F1–F5/S1–S8 应理解为"据此前设计稿梳理的待修项"，而非"经独立审核确认的缺陷"。
- 文中"可运行骨架 / 完整可运行实现"指**设计意图**，仓库尚无任何代码，未经理序运行验证。
- 回测结论成立仍以「multiframe 正确 + signals evidence 完整 + audit 通过 + 参数冻结」为前提，缺一不可。

---

## 第一阶段执行结论（2026-06，真实 TSLA 数据）

> 第一阶段（本 plan 描述的短线多周期）已实现并在真实 TSLA 2020–2026 上完成回测。完整结论见 `docs/research/tsla_chanlun_review.md`。

**结论：walk-forward fail，策略在当前形态下不泛化。**
- 全量 return **−69.08%**（10,110 trades）；benchmark B&H +1,248%、timed B&H +2,292%。
- walk-forward：26 窗 `positive_return_pct` 38.5%（< 60%），`return_consistency=fail`。2020 牛市 4/4 盈、2022 熊市 4/4 亏。
- 根因：1m 级别退出噪声主导（平均持仓 80 min ≪ N=3 天目标），短线形态吃不到趋势；regime 过滤不足以区分牛熊（regime 强化探索已证无效并回滚）。
- 已修复：dedupe bug（−99.6%→−69%）、性能（全量 42min→110s）、cli 凭证变量名。

**这不是实现缺陷**——engine/audit/metrics/walk-forward 均正确、性能达标。是策略形态本身不匹配 TSLA。

## 第二阶段：日线级别重构（待单独 plan）

放弃 1m/5m/15m 多周期 + N 天短线，改为：**日线 fractal/pen/center + 二买三买 + 缠论卖点退出（顶背驰/跌破中枢）+ 去 N 天**（持仓直到卖点）。目标：用日线趋势跟踪替代分钟级噪声短线。

---

## Part 0 · 修订摘要

### v1 问题 → v2 修复 → Task 映射

| v1 问题 | 等级 | v2 修复 | Task |
|---|---|---|---|
| F1 引擎只开不平仓，无 PnL/exit/equity | 致命 | 重写 engine：exit/持仓/止损/强平/equity curve | Task 7（Part 2 §F1） |
| F2 metrics.py 列清单未实现 | 致命 | 新增完整 metrics + 数值测试 | Task 8（Part 2 §F2） |
| F3 pipeline 写死 trade_count=0 | 致命 | pipeline 真正串联全链路 | Task 11（Part 2 §F3） |
| F4 fetch-data CLI 未定义 | 致命 | 新增 providers + fetch-data 命令 | Task 9（Part 2 §F4） |
| F5 reporting/report.py 未实现 | 致命 | 新增 plotly HTML 报告 | Task 10（Part 2 §F5） |
| S1 中枢延伸改 zd/zg | 严重 | 前三笔确定后区间固定 | Task 4（Part 2 §S1） |
| S2 背驰 MACD power 未计算 | 严重 | 新增 MACD histogram 面积 | Task 4（Part 2 §S2） |
| S3 重采样无 closed/label，隐性未来函数 | 严重 | 显式参数 + confirm_ts 协议 + 审计测试 | Task 2/5（Part 2 §S3） |
| S4 三买漏"离开中枢"前提 | 严重 | 补前提检查 | Task 6 |
| S5 包含处理方向不可靠 | 严重 | 用笔方向驱动包含合并 | Task 3 |
| S6 stop fallback 危险 | 严重 | 拒绝反向 stop，非静默 fallback | Task 7 |
| S7 时间退出规则未实现 | 严重 | engine 内置 N 天 time_flat；15:55/15:58 仅作可选日内模式 | Task 7 |
| S8 多周期与 1m 对齐缺失 | 严重 | 离线全量 + confirm_ts 过滤协议 | Task 5 |
| M1/M2 交易日历未用/跨日重采样 | 中 | 引入 exchange-calendars 切日 | Task 2 |
| M3 无 buy-hold benchmark | 中 | metrics 内置 | Task 8 |
| M5/M6 无随机基准/walk-forward | 中 | Task 12 加 monkey 基准 + 滚动窗口 | Task 12 |
| M10 测试全是 smoke | 中 | 每个核心模块配数值断言测试 | 全 Task |

### 架构变更要点（与 v1 最大不同）

1. **多周期事件模型**：1m bar 为**唯一事件时钟**。5m/15m 结构离线全量计算，每个结构元素（Fractal/Pen/Center）带 `confirm_ts`。策略在每个 1m 时刻只消费 `confirm_ts <= current_bar_ts` 的结构。→ 把"防未来函数"从"在线时序正确"降维成"ts 比较"，可单元测试。
2. **confirm_ts 协议**（跨周期统一）：
   - 1m Fractal 的 confirm_ts = 右侧 1m bar 的 ts。
   - 5m/15m 结构的 confirm_ts 必须映射到"该 derived bar 收盘后对应的 1m ts"。例：14:30–14:35 的 5m bar 在 14:35:00 收盘，基于它的分型 confirm_ts ≥ `2024-01-02 14:35:00 ET`。
3. **engine 重写**：事件循环遍历 1m bar，每根 bar 先处理持仓退出（止损/结构/时间），再处理新信号入场（下一根 open 成交）。退出用保守价：盘中触发为 `min(trigger, open)`；仅跨交易日 gap down 穿透时为 `open × gap_factor`。
4. **退出是头等公民**：`Trade` 必须有 entry+exit；`BacktestResult` 必须有 equity curve。

---

## Part 1 · 重构后的 Task 列表（13 个）

### Task 1：项目骨架与依赖（v1 微调）

**Files:** `pyproject.toml`, `README.md`, `configs/tsla_chanlun.yml`, `src/chanback/__init__.py`, `tests/test_import.py`

**vs v1 差异**：依赖新增 `pandas-ta`（或自写 MACD，见 Part 2 §S2）、`alpaca-py`（optional extra）；`configs/tsla_chanlun.yml` 修 `provider: csv` vs parquet 矛盾（M9），新增 `chanlun.stop_buffer_bps`、`portfolio.max_shares_per_trade`、`backtest.bar_label/closed`。

**v2.1 增补（短线策略，见「策略定义与诚实化边界」）**：
- 新增 `chanlun.max_holding_days`（默认 3，**冻结参数**）：N 天时间退出依据，**取代** v2 的 `force_flat_at=15:58` 日内强平。
- 新增 `costs.gap_slip_bps`（默认 5，做 0/5/10 敏感性）：隔夜 gap 止损穿透滑点，应用于止损/结构退出成交价（**不与融资成本混为一谈**）。
- `backtest.no_new_after_min` / `force_flat_at` 改为**可选**（默认 `None`=关闭）。短线允许隔夜，尾盘禁入与日内强平不再硬编码；若需日内模式可显式开启。

- [ ] Step 1: 写依赖（含 optional `[alpaca]`、`[polygon]` extra）
- [ ] Step 2: 写配置 v2（修矛盾 + 补字段）
- [ ] Step 3: 最小 import 测试 + `uv sync --extra dev`
- [ ] Step 4: Commit

**验收**：`uv run pytest tests/test_import.py` 通过。

---

### Task 2：数据 schema、交易日历感知 RTH 过滤与重采样（修 S3/M1/M2）

**Files:** `src/chanback/data/schema.py`, `calendar.py`, `resample.py`；Test: `tests/data/test_resample.py`

**关键设计**：
- `filter_regular_hours` **必须用 exchange-calendars** 判断交易日（M1），半交易日（感恩节 13:00）正确截断。
- `resample_ohlcv` **显式** `closed="left", label="left"`，并按交易日切分（`groupby([symbol, trading_date])` 再 resample），杜绝跨日畸形 bar（M2）。
- 每个 derived bar 额外输出 `bar_close_ts`（该 bar 收盘的 1m ts），供 confirm_ts 协议使用（S3）。

- [ ] Step 1: 写测试，含**数值断言**（5m bar 的 OHLCV、`bar_close_ts`、半交易日截断、跨日不混淆）
- [ ] Step 2: 运行失败
- [ ] Step 3: 实现（参考 Part 2 §S3 的 `bar_close_ts` 约定）
- [ ] Step 4: 验证 2+ 测试通过
- [ ] Step 5: Commit

**验收**：`test_resample` 含 (a) 标准 OHLCV 聚合 (b) `bar_close_ts` 字段正确 (c) 半交易日最后一根 5m bar 正确 (d) 跨日不产生混合 bar。

---

### Task 3：缠论包含处理与分型（修 S5）

**Files:** `chanlun/types.py`, `merge.py`, `fractal.py`；Test: `tests/chanlun/test_fractal.py`

**关键设计（修 S5）**：
- 包含合并的方向由**当前笔的方向**驱动，不是相邻 bar 高低。第一根未定方向时按"向上"默认但标注 `direction_source="default"`。
- 合并后**回溯重检**前一根的包含关系（多级包含）。
- 合并 bar 的 `ts` 取首根；新增 `merged_from: list[int]`（合并了哪些原始 bar 索引，供审计）。
- `detect_fractals`：顶/底互斥（high==low 边界跳过）；每个 Fractal 带 `pivot_ts` + `confirm_ts`。

- [ ] Step 1: 测试（含多级包含、笔方向驱动合并、confirm_ts 分离）
- [ ] Step 2–5: TDD 节奏

**验收**：测试覆盖"三连包含""方向反转后的包含合并"两个 v1 漏掉的 case。

---

### Task 4：笔、中枢（修 S1）、背驰 MACD（修 S2）

**Files:** `chanlun/pen.py`, `center.py`, `divergence.py`，新增 `chanlun/macd.py`；Modify `types.py`；Test: `tests/chanlun/test_pen_center_divergence.py`

**关键设计**：
- **S1 修复**（见 Part 2 §S1）：中枢 zd/zg 由前三笔确定后**固定**，后续笔进入区间只增 `pen_count`，不改区间。
- **S2 修复**（见 Part 2 §S2）：新增 `macd.py` 计算 MACD histogram；笔的 `power = 该笔起止区间内 |histogram| 的面积`。`has_bullish_divergence(previous_pen, current_pen, ratio)` 用笔对象而非裸标量。
- `Pen` 新增 `macd_area: float`（笔区间 |MACD hist| 面积，背驰 power 唯一字段；**无独立 power 字段**，见 §4.3 权威定义）。

- [ ] Step 1: 测试（中枢区间固定、延伸不改 zd/zg；背驰需 lower-low + power 衰减）
- [ ] Step 2–5: TDD

**验收**：`test_center_extension_keeps_range_fixed` 必须断言延伸后 zd/zg 不变（v1 会变）。

---

### Task 5：多周期结构编排 + 未来函数审计（修 S3/S8/M10）

**Files:** 新增 `chanlun/multiframe.py`, `chanlun/audit.py`；Test: `tests/chanlun/test_multiframe.py`, `tests/chanlun/test_future_function_audit.py`

**关键设计（核心架构）**：
- `build_multiframe_view(bars_1m, bars_5m, bars_15m)`：离线全量计算三个周期的 fractal/pen/center，每个元素带 `confirm_ts`。
- `visible_at(structures, ts)`：返回 `confirm_ts <= ts` 的结构子集（这是唯一的"现在能看见什么"入口）。
- **审计模块** `audit.py`：`assert_no_lookahead(signals=..., bars_1m=..., fractals=..., pens=..., centers=...)` —— 对结构、signal 证据链和成交时序做统一断言。

- [ ] Step 1: 测试 —— `test_5m_structure_not_visible_before_bar_close`（在 14:34 的 1m 时刻，14:30–14:35 的 5m bar 结构不可见）
- [ ] Step 2: 测试 —— `test_audit_catches_planted_lookahead`（故意植入一个 confirm_ts > signal.ts 的引用，审计必须报错）
- [ ] Step 3–5: TDD

**验收**：未来函数审计测试存在且能抓出植入的未来函数。**这是整个系统可信度的锚。**

---

### Task 6：策略信号层 —— 三买 / 二买 / 退出 / 止损（修 S4/S6）

**Files:** `strategy/chanlun_strategy.py`；Test: `tests/strategy/test_chanlun_strategy.py`

**关键设计**：
- **S4 修复**：`detect_third_buy` 必须先验证"已有笔终点 > zg"（离开中枢），再验证回抽不破 `zg*(1-tol)`，再验证 1m 向上笔确认。
- **S6 修复**：止损价 = `pullback_low * (1 - stop_buffer_bps/10000)`；若算出的 stop >= entry，**信号作废**（返回 None），不静默 fallback。
- 退出信号：`detect_exit(position, bars, structures)` 产出结构退出 / 顶背驰退出 / 时间强平三类。

- [ ] Step 1: 测试（三买需"离开"前提；反向 stop 作废信号；退出三类各一例）
- [ ] Step 2–5: TDD

**验收**：`test_third_buy_rejected_without_breakout` 必须通过（v1 实现会错放行）。

---

### Task 7：事件驱动回测引擎重写（修 F1/S6/S7）

**Files:** `backtest/orders.py`, `backtest/engine.py`；Test: `tests/backtest/test_engine.py`

**完整实现见 Part 2 §F1。** 关键约束：
- `Trade` 有 entry+exit；`BacktestResult` 有 `equity_curve: pd.Series`（每根 1m bar mark-to-market）。
- 退出优先级（同根 bar 内取最保守）：止损 > 结构退出 > 时间强平。
- 成交价假设：止损/结构退出用 `min(trigger, bar.open)`（gap down 用 open；非 gap 用 trigger）；入场用 `next_bar.open * (1+slip)`。
- 时间规则（v2.1）：默认 **N 天时间退出**（`max_holding_days`，按 ET 交易日计数）；`no_new_after_min`/`force_flat_min` 降为可选日内模式（默认 None=关闭）。

- [ ] Step 1: 测试（**数值断言**：已知 fixture 跑出预期 entry/exit/pnl/equity；止损触发价；gap down 用 open；**gap 滑点**；**N 天 time_flat**；**信号未成交 skipped**）
- [ ] Step 2–5: TDD

**验收**：`test_stop_loss_fills_at_stop_when_no_gap` + `test_stop_loss_uses_open_on_gap_down` + `test_stop_loss_applies_gap_slip` + `test_trade_pnl_deducts_entry_and_exit_commission` + `test_time_flat_after_max_holding_days` + `test_signal_skipped_when_insufficient_cash` 必须通过。

---

### Task 8：metrics 模块 + benchmark（修 F2/M3）

**Files:** `backtest/metrics.py`；Test: `tests/backtest/test_metrics.py`

**完整实现见 Part 2 §F2。** 输出 Part 2 §F2 列出的全部 16 项指标 + `benchmark_buy_hold_return`。

- [ ] Step 1: 测试（用手工构造的 trades + equity curve，断言每项指标数值）
- [ ] Step 2–5: TDD

**验收**：`test_metrics_known_values` 用固定输入断言 sharpe/drawdown/win_rate/profit_factor 的精确值（容差 1e-6）。

---

### Task 9：数据 provider + fetch-data CLI（修 F4）

**Files:** `data/providers.py`, `cli.py`（加 `fetch-data` 命令）；骨架见 Part 2 §F4。

- provider adapter：统一输出 Part 0 的 Bar schema，落地 Parquet。
- 三实现：`CsvProvider`（读已有 parquet/csv）、`AlpacaProvider`（alpaca-py，需 `[alpaca]` extra）、`PolygonProvider`（`[polygon]` extra）。
- `fetch-data --provider X --symbol TSLA --start --end --out`。

- [ ] Step 1: 测试（CsvProvider 读 fixture；Alpaca/Polygon 用 mock）
- [ ] Step 2–5: TDD

**验收**：`chanback fetch-data --provider csv --input data/cache/TSLA_1m.parquet --out data/cache/TSLA_1m.parquet` 可跑通（CSV provider 允许省略 `start/end`，此时只做规范化与落盘）。

---

### Task 10：报告 report.html（修 F5）

**Files:** `reporting/report.py`；骨架见 Part 2 §F5。

- plotly：价格 + 缠论结构（分型/笔/中枢）+ entry/exit 标注 + equity curve。
- 同时输出 `trades.csv`、`metrics.json`、`report.html`。

- [ ] Step 1: 测试（report 文件生成 + 包含关键 DOM 片段）
- [ ] Step 2–5: TDD

---

### Task 11：端到端 pipeline 真实串联（修 F3）

**Files:** `pipeline.py`, `cli.py`（接 `run-backtest`）；完整实现见 Part 2 §F3。

- `run_pipeline` **必须**顺序调用：load → RTH → resample → multiframe structures → signals → engine → metrics → report。**禁止写死 0。**
- smoke test 改为：确定性 fixture 跑出**预期 trade 数 ≥1 且方向正确**，而非"文件存在"。

- [ ] Step 1: 测试（fixture 跑出预期 trade；未来函数审计通过）
- [ ] Step 2–5: TDD

**验收**：`test_pipeline_smoke_produces_real_trades` 断言 `len(trades) >= 1` 且 `metrics["trade_count"] == len(trades)`（v1 这里恒为 0）。

---

### Task 12：真实 TSLA 回测验收 + 样本内外 + 随机基准（修 M5/M6）

**Files:** Modify README/configs；Runtime outputs。

**vs v1 差异**：
- 新增 **monkey 基准**（M5）：相同入场频率下随机入场，对比缠论信号是否显著优于噪声（用 bootstrap 置信区间）。
- 样本内外保留时间切分，但额外加 **walk-forward**（M6）：滚动 12 个月训练窗口评估，避免单切侥幸。
- 样本外 `trade_count >= 30` + `avg_trade_bps > 2× 单边成本` 保持。

- [ ] Step 1: fetch 真实 TSLA 数据
- [ ] Step 2: 跑全量 + 样本内外 + walk-forward + monkey
- [ ] Step 3: 验收 16 指标
- [ ] Step 4: Commit

---

### Task 13：审核与反作弊文档（含诚实化自评）

**Files:** `docs/research/tsla_chanlun_review.md`, `docs/architecture.md`

**vs v1 差异**：
- 审核文档补"未来函数审计结果"（引用 Task 5 的 audit 输出）和"monkey 基准对比"。
- **移除 v1 自评清单里"无占位/全实现"的虚假声明**，改为逐 Task 对照"实现 ↔ 测试 ↔ 验收"的真实勾选。

---

## Part 2 · 致命问题与严重问题详细设计

> 以下代码为**可运行骨架**，直接作为对应 Task 的实现参考。所有时间戳假设 timezone-aware UTC；价格 ET 本地判断。

---

### §F1. 回测引擎重写（修 F1/S6/S7）

#### F1.1 数据类型（`backtest/orders.py`）

```python
from dataclasses import dataclass
from typing import Literal
import pandas as pd

ExitReason = Literal["stop_loss", "structure_exit", "divergence_exit", "time_flat"]


@dataclass(frozen=True)
class Position:
    symbol: str
    entry_ts: pd.Timestamp
    entry_price: float
    shares: int
    stop_level: float
    structure_exit_level: float   # 跌破中枢上沿退出
    entry_commission: float       # 入场佣金，trade-level pnl 需要扣除
    entry_signal_ts: pd.Timestamp # 触发本仓位的入场信号 ts（audit_trades 精确关联）
    entry_signal_kind: str        # second_buy / third_buy / monkey/system equivalent
    entry_reason: str
    entry_trading_date: str       # v2.1：入场所属交易日（ET date），N 天时间退出按交易日计数


@dataclass(frozen=True)
class Trade:
    symbol: str
    entry_ts: pd.Timestamp
    entry_price: float
    exit_ts: pd.Timestamp
    exit_price: float
    shares: int
    exit_reason: ExitReason
    entry_signal_ts: pd.Timestamp
    entry_signal_kind: str
    pnl: float                    # 已扣佣金/滑点
    pnl_bps: float                # 相对入场价
    holding_minutes: int


@dataclass(frozen=True)
class BacktestResult:
    trades: list[Trade]
    equity_curve: pd.Series       # index=bar ts, value=mark-to-market equity
    cash_curve: pd.Series
    commission_paid: float
    slippage_paid: float
    skipped_entry_signals: int    # v2.1（S2）：信号触发但未成交（反向stop/现金不足），审计信号↔成交一致性
    signal_count: int             # v2.1（S2）：入场信号总数；skipped/signal_count 过高=存活偏差风险
```

#### F1.2 引擎（`backtest/engine.py`）

```python
import pandas as pd
from chanback.backtest.orders import BacktestResult, Position, Trade, ExitReason
from chanback.strategy.chanlun_strategy import Signal

NY = "America/New_York"


def _et(ts: pd.Timestamp) -> pd.Timestamp:
    return ts.tz_convert(NY)


def _minutes_since_midnight(ts: pd.Timestamp) -> int:
    et = _et(ts)
    return et.hour * 60 + et.minute


def _trading_date(ts: pd.Timestamp) -> str:
    """ET 交易日（date iso），N 天时间退出按交易日计数（不受半交易日长度影响）。"""
    return _et(ts).date().isoformat()


def run_backtest(
    bars: pd.DataFrame,
    entry_signals: list[Signal],
    exit_signals: list[Signal],          # 结构/背驰退出，ts=触发 bar ts
    initial_cash: float,
    risk_per_trade: float,
    stop_buffer_bps: int,
    slippage_bps: int,
    commission_per_share: float,
    minimum_commission: float,
    max_holding_days: int = 3,            # v2.1：N 天时间退出（取代 force_flat_at 15:58）
    gap_slip_bps: int = 5,                # v2.1：隔夜 gap 止损穿透滑点（成交价真实性，非成本）
    no_new_after_min: int | None = None,  # v2.1：可选日内模式；None=短线允许任意 RTH 时刻入场
    force_flat_min: int | None = None,    # v2.1：可选日内强平；None=关闭，改用 max_holding_days
) -> BacktestResult:
    work = bars.sort_values("ts").reset_index(drop=True)
    entry_by_ts = {s.ts: s for s in entry_signals}
    exit_by_ts = {s.ts: s for s in exit_signals}

    # v2.1：交易日序号（N 天时间退出按交易日计数，不受半交易日长度影响）+ gap 滑点因子
    trading_dates_sorted = sorted({_trading_date(pd.Timestamp(t)) for t in work["ts"]})
    td_ordinal = {d: i for i, d in enumerate(trading_dates_sorted)}
    gap_factor = 1 - gap_slip_bps / 10000   # 隔夜 gap 止损穿透滑点（成交价真实性，非成本）

    cash = initial_cash
    position: Position | None = None
    # 信号在当前 bar 确认，订单在下一根 open 才生效；pending_entry 避免把下一根成交提前反映进当前 equity。
    pending_entry: tuple[Position, float, float, float] | None = None  # position, cash_debit, commission, slippage
    trades: list[Trade] = []
    equity_vals, cash_vals, index_ts = [], [], []
    commission_paid = 0.0
    slippage_paid = 0.0
    skipped_entry_signals = 0              # v2.1（S2）：信号触发但未成交，审计信号↔成交一致性

    def _commission(shares: float) -> float:
        return max(shares * commission_per_share, minimum_commission)

    for i in range(len(work)):
        bar = work.iloc[i]
        ts = pd.Timestamp(bar["ts"])
        minute = _minutes_since_midnight(ts)
        prev_ts = pd.Timestamp(work.iloc[i - 1]["ts"]) if i > 0 else None
        is_new_trading_day = prev_ts is not None and _trading_date(prev_ts) != _trading_date(ts)

        # 下一根 open 成交的订单，在对应 bar 开始时才扣现金并建立持仓
        if pending_entry is not None and pending_entry[0].entry_ts <= ts:
            position, cash_debit, comm, slip = pending_entry
            cash -= cash_debit
            commission_paid += comm
            slippage_paid += slip
            pending_entry = None

        # (1) 持仓中：先检查退出（保守成交价假设）
        if position is not None:
            exit_ts, exit_price, reason = None, None, None
            bar_open, bar_low, bar_close = float(bar["open"]), float(bar["low"]), float(bar["close"])

            def _trigger_fill(trigger: float) -> float:
                base = min(trigger, bar_open)
                # gap_slip_bps 只用于隔夜/跨交易日 gap down 穿透；普通盘中 stop 不额外乘 gap_factor。
                if is_new_trading_day and bar_open < trigger:
                    return base * gap_factor
                return base

            # 止损：gap down 用 open，否则用 stop；隔夜 gap down 才乘 gap_factor 反映穿透滑点。
            if bar_low <= position.stop_level:
                exit_price = _trigger_fill(position.stop_level)
                exit_ts, reason = ts, "stop_loss"
            # 结构退出（跌破中枢上沿）：同样只在跨交易日 gap down 时乘 gap_factor。
            elif position.structure_exit_level is not None and bar_low <= position.structure_exit_level:
                exit_price = _trigger_fill(position.structure_exit_level)
                exit_ts, reason = ts, "structure_exit"
            # 信号退出（顶背驰），当根 close 成交
            elif ts in exit_by_ts:
                exit_price = bar_close
                exit_ts, reason = ts, exit_by_ts[ts].kind if exit_by_ts[ts].kind in ("divergence_exit",) else "structure_exit"
            # 时间退出：N 天短线（v2.1，取代 15:58 日内强平）
            elif td_ordinal[_trading_date(ts)] - td_ordinal[position.entry_trading_date] >= max_holding_days:
                exit_price = bar_close
                exit_ts, reason = ts, "time_flat"
            # 可选日内强平（force_flat_min 非 None 时启用，默认关闭）
            elif force_flat_min is not None and minute >= force_flat_min:
                exit_price = bar_close
                exit_ts, reason = ts, "time_flat"

            if exit_ts is not None:
                gross = exit_price * position.shares
                comm = _commission(position.shares)
                proceeds = gross - comm
                cost = position.entry_price * position.shares
                pnl = proceeds - cost - position.entry_commission
                holding = int((exit_ts - position.entry_ts).total_seconds() // 60)
                trades.append(Trade(
                    symbol=position.symbol, entry_ts=position.entry_ts, entry_price=position.entry_price,
                    exit_ts=exit_ts, exit_price=exit_price, shares=position.shares,
                    exit_reason=reason, entry_signal_ts=position.entry_signal_ts,
                    entry_signal_kind=position.entry_signal_kind, pnl=pnl,
                    pnl_bps=pnl / cost * 10000 if cost > 0 else 0.0,
                    holding_minutes=holding,
                ))
                cash += proceeds
                commission_paid += comm
                position = None

        # (2) 无持仓：检查入场（信号在当根 ts 确认 → 下一根 open 成交）
        if position is None and pending_entry is None and i + 1 < len(work):
            sig = entry_by_ts.get(ts)
            # 时间规则：no_new_after_min=None（短线默认）则不限；日内模式才检查
            time_ok = no_new_after_min is None or minute < no_new_after_min
            if sig is not None and time_ok:
                next_bar = work.iloc[i + 1]
                fill = round(float(next_bar["open"]) * (1 + slippage_bps / 10000), 6)
                stop = sig.stop_level * (1 - stop_buffer_bps / 10000)
                # S6: 反向 stop 直接作废，不静默 fallback
                if stop >= fill:
                    skipped_entry_signals += 1     # 作废也计入 skipped，供审计
                else:
                    risk_per_share = fill - stop
                    risk_budget = cash * risk_per_trade
                    shares = int(risk_budget // risk_per_share)
                    max_shares_by_cash = int((cash - minimum_commission) // fill)
                    shares = max(0, min(shares, max_shares_by_cash))
                    if shares >= 1:
                        comm = _commission(shares)
                        slip = (fill - float(next_bar["open"])) * shares
                        pending_entry = (Position(
                            symbol=str(next_bar["symbol"]), entry_ts=pd.Timestamp(next_bar["ts"]),
                            entry_price=fill, shares=shares, stop_level=stop,
                            structure_exit_level=sig.price_level, entry_commission=comm,
                            entry_signal_ts=sig.ts, entry_signal_kind=sig.kind, entry_reason=sig.reason,
                            entry_trading_date=_trading_date(pd.Timestamp(next_bar["ts"])),
                        ), fill * shares + comm, comm, slip)
                    else:
                        skipped_entry_signals += 1  # v2.1（S2）：现金不足未成交，记录而非静默丢

        # (3) mark-to-market equity
        mtm = 0.0
        if position is not None:
            mtm = position.shares * float(bar["close"])
        equity_vals.append(cash + mtm)
        cash_vals.append(cash)
        index_ts.append(ts)

    # 数据结束仍持仓 → 用最后一根 close 强平（兜底，非策略 time_flat）
    if position is not None:
        last = work.iloc[-1]
        exit_price = float(last["close"])
        gross = exit_price * position.shares
        comm = _commission(position.shares)
        cash += gross - comm
        commission_paid += comm
        trades.append(Trade(
            symbol=position.symbol, entry_ts=position.entry_ts, entry_price=position.entry_price,
            exit_ts=pd.Timestamp(last["ts"]), exit_price=exit_price, shares=position.shares,
            exit_reason="time_flat", entry_signal_ts=position.entry_signal_ts,
            entry_signal_kind=position.entry_signal_kind,
            pnl=(gross - comm) - position.entry_price * position.shares - position.entry_commission,
            pnl_bps=((gross - comm) - position.entry_price * position.shares - position.entry_commission)
                    / (position.entry_price * position.shares) * 10000,
            holding_minutes=int((pd.Timestamp(last["ts"]) - position.entry_ts).total_seconds() // 60),
        ))
        equity_vals[-1] = cash

    equity_curve = pd.Series(equity_vals, index=pd.DatetimeIndex(index_ts, tz="UTC"), name="equity")
    cash_curve = pd.Series(cash_vals, index=equity_curve.index, name="cash")
    return BacktestResult(
        trades=trades, equity_curve=equity_curve, cash_curve=cash_curve,
        commission_paid=commission_paid, slippage_paid=slippage_paid,
        skipped_entry_signals=skipped_entry_signals, signal_count=len(entry_signals),
    )
```

#### F1.3 关键测试（`tests/backtest/test_engine.py`，必须含数值断言）

```python
import pandas as pd
import pytest
from chanback.backtest.engine import run_backtest
from chanback.strategy.chanlun_strategy import Signal

def _bars(rows):
    return pd.DataFrame(rows)

def test_stop_loss_fills_at_stop_when_no_gap():
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100.5,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":101,"high":102,"low":100,"close":101,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:32:00+00:00"),"open":101,"high":101,"low":95,"close":95,"volume":1000},
    ])
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 96.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=100000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0,
                       gap_slip_bps=0)   # 隔离 gap 滑点，单独测纯止损逻辑
    assert len(res.trades) == 1
    t = res.trades[0]
    # 入场在 14:31 open=101；止损 96；14:32 low=95 触及，无 gap → 成交价=96
    assert t.entry_price == 101.0
    assert t.exit_reason == "stop_loss"
    assert t.exit_price == 96.0

def test_stop_loss_applies_gap_slip():   # v2.1：gap 止损穿透滑点专项
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100.5,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":101,"high":102,"low":100,"close":101,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-03T14:30:00+00:00"),"open":90,"high":91,"low":89,"close":90,"volume":1000},
    ])
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 96.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=100000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0,
                       gap_slip_bps=10)  # gap_factor=0.999
    # 跨交易日 gap down open=90 < stop=96 → 成交价=open×gap_factor=89.91
    assert res.trades[0].exit_price == pytest.approx(90.0 * 0.999)

def test_stop_loss_uses_open_on_gap_down():
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100.5,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":101,"high":102,"low":100,"close":101,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:32:00+00:00"),"open":90,"high":91,"low":89,"close":90,"volume":1000},
    ])
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 96.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=100000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0,
                       gap_slip_bps=0)
    # 14:32 gap down open=90 < stop=96 → 用 open=90（更差）
    assert res.trades[0].exit_price == 90.0

def test_trade_pnl_deducts_entry_and_exit_commission():   # v2.1：trade-level pnl 与 equity 口径一致
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100.5,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":101,"high":102,"low":100,"close":101,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:32:00+00:00"),"open":101,"high":101,"low":95,"close":95,"volume":1000},
    ])
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 96.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=100000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=1,
                       gap_slip_bps=0)
    # shares=200；gross loss=(96-101)*200=-1000；entry+exit minimum commission=2 → pnl=-1002
    assert res.trades[0].pnl == pytest.approx(-1002.0)

def test_inverted_stop_rejects_signal_and_records_skip():   # v2.1（S2）：作废计入 skipped
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100.5,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":101,"high":102,"low":100,"close":101,"volume":1000},
    ])
    # stop_level=105 > 入场 fill=101 → 信号应作废
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 105.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=100000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0)
    assert len(res.trades) == 0
    assert res.equity_curve.iloc[-1] == 100000  # 现金未动
    assert res.signal_count == 1
    assert res.skipped_entry_signals == 1       # 作废被记录，非静默

def test_signal_skipped_when_insufficient_cash():   # v2.1（S2）：现金不足未成交
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100.5,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":300,"high":301,"low":100,"close":300,"volume":1000},
    ])
    # 现金仅 200，fill≈300 买不起 1 股 → shares=0，信号 skipped（非静默丢）
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 99.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=200, risk_per_trade=0.5,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0)
    assert len(res.trades) == 0
    assert res.skipped_entry_signals == 1

def test_time_flat_after_max_holding_days():   # v2.1：N 天时间退出（取代 15:58）
    # 跨 2 个交易日：day1 入场，max_holding_days=1 → day2 强平
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":100,"high":101,"low":99,"close":100,"volume":1000},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-03T14:30:00+00:00"),"open":105,"high":106,"low":104,"close":105,"volume":1000},
    ])
    entry = [Signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100.0, 95.0, "t", (), "system")]
    res = run_backtest(bars, entry, [], initial_cash=100000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0,
                       max_holding_days=1, gap_slip_bps=0)
    assert len(res.trades) == 1
    assert res.trades[0].exit_reason == "time_flat"
    # exit 在 day2（2024-01-03），entry 在 day1（2024-01-02），跨 1 个交易日 = max_holding_days
    assert pd.Timestamp(res.trades[0].exit_ts).date().isoformat() == "2024-01-03"

def test_equity_curve_length_matches_bars():
    bars = _bars([
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:30:00+00:00"),"open":100,"high":101,"low":99,"close":100,"volume":1},
        {"symbol":"TSLA","ts":pd.Timestamp("2024-01-02T14:31:00+00:00"),"open":100,"high":101,"low":99,"close":100,"volume":1},
    ])
    res = run_backtest(bars, [], [], initial_cash=10000, risk_per_trade=0.01,
                       stop_buffer_bps=0, slippage_bps=0, commission_per_share=0, minimum_commission=0)
    assert len(res.equity_curve) == 2  # v1 没有这条
```

> **设计要点回顾**：退出在当根 bar 用"保守价"成交——止损/结构退出盘中触发为 `min(trigger, open)`；仅跨交易日 gap down 穿透时为 `open × gap_factor`。入场在**下一根** open 成交，保证"信号确认后才动手"。equity_curve 与 bars 等长，是所有指标的基础。时间规则：v2.1 默认 **N 天时间退出**（按 ET 交易日计数），15:55/15:58 日内模式降级为可选（`no_new_after_min`/`force_flat_min` 默认 None）。

---

### §F2. metrics 模块（修 F2/M3）

```python
# backtest/metrics.py
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
from chanback.backtest.orders import BacktestResult


def _latest_center_zg(view, ts):
    """visible_at(ts) 下 15m 最新中枢上沿（无未来函数）；无中枢返回 None。"""
    if view is None:
        return None
    c = view.visible_at(ts).tf15m.latest_center
    return c.zg if c is not None else None


def _regime_defined_pct(view, bars) -> float | None:
    """v2.1：15m 能给出明确方向（有可见 center）的 bar 占比；view=None 返回 None。<0.5 → '大级别定方向'失效。"""
    if view is None:
        return None
    if len(bars) == 0:
        return 0.0
    work = bars.sort_values("ts")
    defined = sum(1 for ts in work["ts"] if _latest_center_zg(view, pd.Timestamp(ts)) is not None)
    return defined / len(work)


def _timed_buy_hold_return(view, bars) -> float | None:
    """v2.1：择时 B&H——上一根已确认 uptrend 决定下一段是否持有，避免当前 close lookahead。"""
    if view is None:
        return None
    work = bars.sort_values("ts")
    eq, prev, in_market = 1.0, None, False
    for ts, close in zip(work["ts"], work["close"]):
        ts, close = pd.Timestamp(ts), float(close)
        if prev is None:
            zg = _latest_center_zg(view, ts)
            in_market = zg is not None and close > zg
            prev = close
            continue
        if in_market:   # 用上一根 bar 收盘后确定的状态吃 prev→close 这段收益
            eq *= close / prev
        zg = _latest_center_zg(view, ts)
        in_market = zg is not None and close > zg
        prev = close
    return eq - 1.0


def compute_metrics(result: BacktestResult, bars: pd.DataFrame, initial_cash: float,
                    view=None) -> dict:
    """v2.1：view 非 None 时增算 regime_defined_pct 与择时 B&H（需逐 bar visible_at，性能见 §5.8）。"""
    eq = result.equity_curve.dropna()
    ending_equity = float(eq.iloc[-1])
    total_return = ending_equity / initial_cash - 1.0

    # max drawdown
    running_max = eq.cummax()
    dd = (eq - running_max) / running_max
    max_drawdown = float(dd.min())

    # sharpe（按交易日聚合的 per-day returns，年化 252）
    daily = eq.resample("1B").last().dropna().pct_change().dropna()
    if len(daily) > 1 and daily.std() > 0:
        sharpe = float(daily.mean() / daily.std() * math.sqrt(252))
    else:
        sharpe = 0.0

    # trade-level
    trades = result.trades
    trade_count = len(trades)
    wins = [t for t in trades if t.pnl > 0]
    losses = [t for t in trades if t.pnl <= 0]
    win_rate = len(wins) / trade_count if trade_count else 0.0
    gross_profit = sum(t.pnl for t in wins)
    gross_loss = -sum(t.pnl for t in losses)
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")
    avg_bps = float(np.mean([t.pnl_bps for t in trades])) if trades else 0.0
    avg_hold = float(np.mean([t.holding_minutes for t in trades])) if trades else 0.0

    # exposure（持仓 RTH bar 占比；跨夜自然分钟不进入分母，避免 N 天短线下 exposure > 100%）
    bar_ts = pd.to_datetime(bars["ts"], utc=True)
    held_bars = sum(int(((bar_ts >= t.entry_ts) & (bar_ts <= t.exit_ts)).sum()) for t in trades)
    total_bars = len(bars)
    exposure = held_bars / total_bars if total_bars else 0.0

    # turnover（双边成交额 / 初始资金）
    turnover = sum(t.entry_price * t.shares + t.exit_price * t.shares for t in trades) / initial_cash

    # benchmark buy & hold（用首尾 close）——裸全期 B&H，含全部隔夜 drift，与短线策略口径不同，仅作参考
    rth = bars.sort_values("ts")
    bh = float(rth.iloc[-1]["close"]) / float(rth.iloc[0]["open"]) - 1.0
    # v2.1：择时 B&H（15m uptrend 持有、否则空仓）——同口径吃隔夜 drift，与策略的差值才是"小级别回踩入场"的增量 alpha
    timed_bh = _timed_buy_hold_return(view, bars)
    regime_def = _regime_defined_pct(view, bars)

    return {
        "period_start": str(bars["ts"].min()),
        "period_end": str(bars["ts"].max()),
        "initial_cash": initial_cash,
        "ending_equity": ending_equity,
        "total_return": total_return,
        "benchmark_buy_hold_return": bh,             # 裸全期 B&H（含隔夜 drift，口径不同，仅参考）
        "benchmark_timed_buy_hold_return": timed_bh,  # v2.1：择时 B&H（15m uptrend 持有），同口径主基准
        "regime_defined_pct": regime_def,             # v2.1：15m 给出明确方向的时间占比；<0.5 则"大级别定方向"失效
        "max_drawdown": max_drawdown,
        "sharpe": sharpe,
        "trade_count": trade_count,
        "win_rate": win_rate,
        "profit_factor": profit_factor,
        "average_trade_bps": avg_bps,
        "average_holding_minutes": avg_hold,
        "exposure_time_pct": exposure,
        "turnover": turnover,
        "commission_paid": result.commission_paid,
        "slippage_paid": result.slippage_paid,
    }


def write_metrics(metrics: dict, out_path: Path) -> None:
    out_path.write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
```

**测试**（`tests/backtest/test_metrics.py`）必须用手工构造的 equity_curve + trades 断言 `sharpe / max_drawdown / win_rate / profit_factor` 的精确值（容差 1e-6），禁止只测"字段存在"。

---

### §F3. 端到端 pipeline 真实串联（修 F3）

```python
# pipeline.py
from dataclasses import dataclass
from pathlib import Path
import pandas as pd
from chanback.backtest.engine import run_backtest
from chanback.backtest.metrics import compute_metrics, write_metrics
from chanback.chanlun.audit import run_full_audit
from chanback.chanlun.multiframe import build_multiframe_view
from chanback.data.calendar import filter_regular_hours
from chanback.data.resample import resample_ohlcv
from chanback.reporting.report import write_report
from chanback.strategy.chanlun_strategy import generate_signals


@dataclass(frozen=True)
class PipelineResult:
    output_dir: Path
    trade_count: int


def run_pipeline(
    input_path: Path, output_dir: Path, symbol: str, initial_cash: float,
    config: dict,
) -> PipelineResult:
    output_dir.mkdir(parents=True, exist_ok=True)
    bars_1m = pd.read_parquet(input_path) if input_path.suffix == ".parquet" \
        else pd.read_csv(input_path, parse_dates=["ts"])
    bars_1m = bars_1m[bars_1m["symbol"] == symbol].sort_values("ts")

    # 1) RTH
    bars_1m = filter_regular_hours(bars_1m)
    # 2) 多周期
    bars_5m = resample_ohlcv(bars_1m, "5min", closed="left", label="left")
    bars_15m = resample_ohlcv(bars_1m, "15min", closed="left", label="left")
    # 3) 结构（离线全量，带 confirm_ts）
    view = build_multiframe_view(bars_1m, bars_5m, bars_15m, config["chanlun"])
    # 4) 信号（三买/二买 + 退出，全部带 confirm_ts）
    entries, exits = generate_signals(view, bars_1m, config)
    pre = run_full_audit(
        fractals=list(view.all_fractals()), pens=list(view.all_pens()), centers=list(view.all_centers()),
        signals=entries + exits, bars_1m=bars_1m,
        resample_config=("left", "left", 5), macd_adjust=False,
        center_expected_zd=view.center_initial_zd, center_expected_zg=view.center_initial_zg,
    )
    if not pre.passed:
        raise RuntimeError(f"pipeline aborted before engine: {pre.errors} lookahead errors")
    # 5) 回测
    result = run_backtest(
        bars_1m, entries, exits,
        initial_cash=initial_cash,
        risk_per_trade=config["portfolio"]["risk_per_trade"],
        stop_buffer_bps=config["chanlun"]["stop_buffer_bps"],
        slippage_bps=config["costs"]["slippage_bps"],
        commission_per_share=config["costs"]["commission_per_share"],
        minimum_commission=config["costs"]["minimum_commission"],
        max_holding_days=config["chanlun"]["max_holding_days"],
        gap_slip_bps=config["costs"]["gap_slip_bps"],
        no_new_after_min=config.get("backtest", {}).get("no_new_after_min"),
        force_flat_min=config.get("backtest", {}).get("force_flat_min"),
    )
    post = run_full_audit(trades=result.trades, signals=entries)
    if not post.passed:
        raise RuntimeError(f"pipeline aborted after engine: {post.errors} trade audit errors")
    # 6) 指标 + 报告（v2.1：传 view 增算 regime_defined_pct 与择时 B&H）
    metrics = compute_metrics(result, bars_1m, initial_cash, view=view)
    _write_trades(result.trades, output_dir / "trades.csv")
    write_metrics(metrics, output_dir / "metrics.json")
    write_report(bars_1m, view, result, metrics, output_dir / "report.html")
    return PipelineResult(output_dir=output_dir, trade_count=len(result.trades))


def _write_trades(trades, path: Path) -> None:
    rows = [{
        "symbol": t.symbol, "entry_ts": t.entry_ts, "entry_price": t.entry_price,
        "exit_ts": t.exit_ts, "exit_price": t.exit_price, "shares": t.shares,
        "entry_signal_ts": t.entry_signal_ts, "entry_signal_kind": t.entry_signal_kind,
        "exit_reason": t.exit_reason, "pnl": t.pnl, "pnl_bps": t.pnl_bps,
        "holding_minutes": t.holding_minutes,
    } for t in trades]
    pd.DataFrame(rows).to_csv(path, index=False)
```

**测试**必须断言：确定性 fixture 下 `trade_count >= 1` 且 `metrics["trade_count"] == len(trades)`（v1 恒为 0）。同时跑两段 audit：(1) engine 前 `audit.assert_no_lookahead(signals=entries + exits, bars_1m=bars_1m, fractals=list(view.all_fractals()), pens=list(view.all_pens()), centers=list(view.all_centers()))`；(2) engine 后 `audit.assert_no_lookahead(trades=result.trades, signals=entries)`，两者都必须通过。

---

### §F4. 数据 provider + fetch-data（修 F4）

```python
# data/providers.py
from pathlib import Path
from typing import Protocol
import pandas as pd

class Provider(Protocol):
    def fetch_bars(self, symbol: str, start: str | None, end: str | None) -> pd.DataFrame: ...

class CsvProvider:
    def __init__(self, input_path: Path): self.input_path = input_path
    def fetch_bars(self, symbol, start, end) -> pd.DataFrame:
        df = pd.read_parquet(self.input_path) if self.input_path.suffix == ".parquet" \
            else pd.read_csv(self.input_path, parse_dates=["ts"])
        df = df[df["symbol"] == symbol]
        if start is not None:
            df = df[df["ts"] >= pd.Timestamp(start)]
        if end is not None:
            df = df[df["ts"] <= pd.Timestamp(end)]
        return _normalize(df)

class AlpacaProvider:
    """需安装 [alpaca] extra: alpaca-py。用 historical bars API 拉 1m bars。"""
    def __init__(self, key_id: str, secret_key: str):
        from alpaca.data.historical import StockHistoricalDataClient
        self.client = StockHistoricalDataClient(key_id, secret_key)
    def fetch_bars(self, symbol, start, end) -> pd.DataFrame:
        import time
        from alpaca.data.requests import StockBarsRequest
        from alpaca.data.timeframe import TimeFrame
        if start is None or end is None:
            raise ValueError("AlpacaProvider requires start and end")
        # 全量 2020–2026 ≈ 66 万根 1m bar，单次请求拿不完（limit≤10000）→ 按月分段拉取 + sleep 避免限速。
        # adjustment="all"：拆股+分红全调整（与 Polygon adjusted=true 对齐；TSLA 2020-08 1:5 拆股必须调整）。
        frames = []
        cur, stop = pd.Timestamp(start), pd.Timestamp(end)
        while cur < stop:
            nxt = min(cur + pd.DateOffset(months=1), stop)
            req = StockBarsRequest(symbol_or_symbols=symbol, timeframe=TimeFrame.Minute,
                                   start=cur, end=nxt, adjustment="all", limit=10000)
            frames.append(self.client.get_stock_bars(req).df.reset_index())
            cur = nxt
            time.sleep(0.3)   # 礼貌限速（数据 API ~200 req/min）
        raw = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        return _normalize(raw.rename(columns={"timestamp": "ts"}))

class PolygonProvider:
    """需安装 [polygon] extra: requests。用 aggregates API 拉 1m bars。"""
    def __init__(self, api_key: str):
        self.api_key = api_key
    def fetch_bars(self, symbol, start, end) -> pd.DataFrame:
        if start is None or end is None:
            raise ValueError("PolygonProvider requires start and end")
        import requests
        url = f"https://api.polygon.io/v2/aggs/ticker/{symbol}/range/1/minute/{start}/{end}"
        params = {"adjusted": "true", "sort": "asc", "limit": 50000, "apiKey": self.api_key}
        rows = []
        while url:
            resp = requests.get(url, params=params, timeout=30)
            resp.raise_for_status()
            payload = resp.json()
            rows.extend(payload.get("results", []))
            url = payload.get("next_url")
            params = {"apiKey": self.api_key} if url else None
        raw = pd.DataFrame(rows).rename(columns={"t": "ts", "o": "open", "h": "high", "l": "low", "c": "close", "v": "volume"})
        if raw.empty:
            return _normalize(pd.DataFrame(columns=["symbol", "ts", "open", "high", "low", "close", "volume"]))
        raw["symbol"] = symbol
        raw["ts"] = pd.to_datetime(raw["ts"], unit="ms", utc=True)
        return _normalize(raw)

def _normalize(df: pd.DataFrame) -> pd.DataFrame:
    cols = ["symbol", "ts", "open", "high", "low", "close", "volume"]
    df = df[cols].copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True)
    df["source"] = "provider"; df["adjusted"] = True
    return df.sort_values("ts").drop_duplicates(subset=["symbol", "ts"]).reset_index(drop=True)
```

`cli.py` 增加：
```python
@app.command("fetch-data")
def fetch_data(provider: str = typer.Option(...), symbol: str = typer.Option(...),
               start: str | None = typer.Option(None), end: str | None = typer.Option(None),
               out: Path = typer.Option(...),
               input_path: Path | None = typer.Option(None, "--input", "--input-path")):
    p = _make_provider(provider, input_path)
    df = p.fetch_bars(symbol, start, end)
    df.to_parquet(out)
    typer.echo(f"wrote {out} ({len(df)} bars)")


def _make_provider(provider: str, input_path: Path | None):
    """凭证一律从环境变量读，绝不硬编码或写进 configs/*.yml（防 git 泄露）。"""
    import os
    if provider == "csv":
        if input_path is None:
            raise ValueError("csv provider 需要 --input 指向已有 parquet/csv")
        return CsvProvider(input_path)
    if provider == "alpaca":
        key_id = os.environ.get("APCA_API_KEY_ID")
        secret = os.environ.get("APCA_API_SECRET_KEY")
        if not key_id or not secret:
            raise RuntimeError("Alpaca 凭证缺失：export APCA_API_KEY_ID / APCA_API_SECRET_KEY")
        return AlpacaProvider(key_id, secret)
    if provider == "polygon":
        api_key = os.environ.get("POLYGON_API_KEY")
        if not api_key:
            raise RuntimeError("Polygon 凭证缺失：export POLYGON_API_KEY")
        return PolygonProvider(api_key)
    raise ValueError(f"unknown provider: {provider}")
```

#### 凭证与数据安全（Task 9 前置，必读）

- **凭证 = 数据供应商的 API 密钥**（Alpaca 的 `key_id`+`secret_key` / Polygon 的 `api_key`），用于认证与限速。`CsvProvider` 无需凭证。
- **存放**：一律环境变量（`APCA_API_KEY_ID` / `APCA_API_SECRET_KEY` / `POLYGON_API_KEY`），**绝不**写进 `configs/*.yml` 或代码——`.gitignore` 已排除 `.env`。
- **Alpaca 免费层获取**：注册 `alpaca.markets` → Dashboard → API Keys 生成一对（paper trading key 即可拉历史）。免费层 IEX 1m bar 历史覆盖 2020–2026；数据 API ~200 req/min。
- **TSLA 拆股**：2020-08-31 有 1:5 拆股，**必须用 adjusted 数据**。Alpaca 用 `adjustment="all"`（拆股+分红全调整）、Polygon 用 `adjusted=true`，两者口径一致；勿用 `adjustment="split"`（漏分红）或混 raw。
- **首次拉取后**：`fetch-data` 落盘 `data/cache/TSLA_1m.parquet`，后续 pipeline 走 `CsvProvider` 读 parquet，不重复联网。`data/cache/` 与 `outputs/` 已在 `.gitignore`（体积大 + license，不入库）。

---

### §F5. 报告 report.html（修 F5）

```python
# reporting/report.py
from pathlib import Path
import pandas as pd, plotly.graph_objects as go
from plotly.subplots import make_subplots
from chanback.chanlun.multiframe import MultiFrameView
from chanback.backtest.orders import BacktestResult

def write_report(bars: pd.DataFrame, view: MultiFrameView, result: BacktestResult,
                 metrics: dict, out_path: Path) -> None:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.7, 0.3],
                        vertical_spacing=0.08, subplot_titles=("Price + ChanLun + Trades", "Equity"))
    fig.add_trace(go.Candlestick(x=bars["ts"], open=bars["open"], high=bars["high"],
                                 low=bars["low"], close=bars["close"], name="1m"), row=1, col=1)
    # 分型/笔/中枢标注（从 view 提取 confirm_ts 已过的结构）
    _add_chanlun_overlays(fig, view, row=1)
    # entry/exit 标注
    for t in result.trades:
        fig.add_vline(x=t.entry_ts, line_dash="dot", line_color="green", row=1, col=1)
        fig.add_vline(x=t.exit_ts, line_dash="dot", line_color="red", row=1, col=1)
    fig.add_trace(go.Scatter(x=result.equity_curve.index, y=result.equity_curve.values,
                             name="equity", line_color="blue"), row=2, col=1)
    title = f"TSLA ChanLun | return={metrics['total_return']:.2%} sharpe={metrics['sharpe']:.2f} mdd={metrics['max_drawdown']:.2%}"
    fig.update_layout(title=title, xaxis_rangeslider_visible=False, template="plotly_dark")
    out_path.write_text(fig.to_html(include_plotlyjs="cdn"), encoding="utf-8")

def _add_chanlun_overlays(fig, view, row):
    """遍历 view 的 pens/centers 画线段/矩形；允许结构为空。"""
    for pen in view.all_pens():
        fig.add_trace(
            go.Scatter(
                x=[pen.start.pivot_ts, pen.end.pivot_ts],
                y=[pen.start.price, pen.end.price],
                mode="lines",
                line=dict(width=1, color="rgba(255,255,255,0.55)"),
                name=f"pen-{pen.direction}",
                showlegend=False,
            ),
            row=row,
            col=1,
        )
    for center in view.all_centers():
        fig.add_shape(
            type="rect",
            x0=center.start_ts,
            x1=center.end_ts,
            y0=center.zd,
            y1=center.zg,
            line=dict(color="rgba(255,165,0,0.55)", width=1),
            fillcolor="rgba(255,165,0,0.12)",
            row=row,
            col=1,
        )
```

---

### §S1. 中枢算法修复（修 S1）

```python
# chanlun/center.py（重写 build_centers）
from chanback.chanlun.types import Center, Pen

def build_centers(pens: list[Pen]) -> list[Center]:
    centers: list[Center] = []
    i = 0
    while i + 2 < len(pens):
        window = pens[i:i+3]
        zd = max(p.low for p in window)   # 前三笔确定
        zg = min(p.high for p in window)
        if zg > zd:
            # 延伸：只增 pen_count，不改 zd/zg
            end = i + 3
            while end < len(pens):
                nxt = pens[end]
                if nxt.low <= zg and nxt.high >= zd:   # 与固定区间有交集
                    end += 1
                    continue
                break
            centers.append(Center(
                start_ts=window[0].start_confirm_ts,
                end_ts=pens[end-1].end_confirm_ts,
                zd=zd, zg=zg, pen_count=end - i,
            ))
            i = end
        else:
            i += 1
    return centers
```

**测试**：`test_center_extension_keeps_zd_zg_fixed` —— 构造一个中枢 + 多根延伸笔，断言延伸后 `zd/zg` 与初值完全相等（v1 会收缩）。

---

### §S2. MACD 背驰（修 S2）

```python
# chanlun/macd.py
import pandas as pd

def macd_histogram(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.Series:
    ema_fast = close.ewm(span=fast, adjust=False).mean()
    ema_slow = close.ewm(span=slow, adjust=False).mean()
    macd = ema_fast - ema_slow
    signal_line = macd.ewm(span=signal, adjust=False).mean()
    return macd - signal_line  # histogram

def pen_power(hist: pd.Series, pen) -> float:
    """笔价格区间内 |MACD histogram| 的面积（矩形求和、bar 等权），赋给 Pen.macd_area 作背驰 power。

    ts 语义：取笔两端分型的 pivot_ts（价格区间端点），非 confirm_ts——
    power 衡量"这笔推动的力度"，应取价格走过的区间，而非确认时刻。
    """
    seg = hist.loc[pen.start.pivot_ts:pen.end.pivot_ts]
    return float(seg.abs().sum())
```

```python
# chanlun/divergence.py（改用 Pen 对象）
from chanback.chanlun.types import Pen

def has_bullish_divergence(prev: Pen, cur: Pen, ratio: float) -> bool:
    return cur.low < prev.low and cur.macd_area < prev.macd_area * ratio

def has_bearish_divergence(prev: Pen, cur: Pen, ratio: float) -> bool:
    return cur.high > prev.high and cur.macd_area < prev.macd_area * ratio
```

`Pen` 新增 `macd_area: float`，在 `build_pens` 时由 `pen_power` 填充。

---

### §S3. 重采样未来函数防护（修 S3）

`resample_ohlcv` 必须显式 `closed/label` 并输出 `bar_close_ts`：

```python
# chanlun/data/resample.py（关键改动）
import pandas as pd

def resample_ohlcv(df: pd.DataFrame, timeframe: str, closed: str = "left", label: str = "left") -> pd.DataFrame:
    if df.empty: return df.copy()
    work = df.copy()
    work["ts"] = pd.to_datetime(work["ts"], utc=True)
    work["trade_date"] = work["ts"].dt.tz_convert("America/New_York").dt.date  # 按交易日切分
    work = work.sort_values("ts").set_index("ts")
    parts = []
    for (_, td), grp in work.groupby(["symbol", "trade_date"]):
        agg = grp.resample(timeframe, closed=closed, label=label).agg(
            {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
        agg = agg.dropna(subset=["open", "high", "low", "close"]).reset_index()
        agg["symbol"] = grp["symbol"].iloc[0]; agg["trade_date"] = td
        parts.append(agg)
    out = pd.concat(parts, ignore_index=True)
    # bar_close_ts = label + timeframe（14:30 的 5m bar 收盘于 14:35）
    td_minutes = int(timeframe[:-3]) if timeframe.endswith("min") else 5
    out["bar_close_ts"] = out["ts"] + pd.Timedelta(minutes=td_minutes)
    return out.sort_values("ts").reset_index(drop=True)
```

**confirm_ts 协议**：任何基于一根 derived bar 的结构，其 `confirm_ts >= bar_close_ts`。`multiframe.visible_at(view, ts)` 用此过滤——**这是防未来函数的唯一闸门**，Task 5 的审计测试针对它。

---

## 附录 · 执行顺序与依赖

```
Task 1 → Task 2 → Task 3 → Task 4 → Task 5（审计锚）
                                          ↓
                            Task 6 → Task 7（§F1）→ Task 8（§F2）
                                          ↓
                            Task 9（§F4）→ Task 10（§F5）→ Task 11（§F3）
                                          ↓
                                   Task 12 → Task 13
```

**不可跳过的硬门禁**：
- Task 5 的未来函数审计测试必须先过，才允许 Task 6 以后依赖它。
- Task 11 的 pipeline 测试必须断言 `trade_count >= 1`（v1 的 0 是红线）。
- Task 7 的 engine 测试必须含：gap-down 用 open、**gap 滑点（v2.1）**、反向 stop 作废、**N 天 time_flat（v2.1）**、**信号未成交 skipped（v2.1）**、equity_curve 等长。
- **v2.1**：audit `audit_trades` 必须通过 `Trade.entry_signal_ts` 精确关联 trade 到触发入场 signal，并断言 `entry_ts > signal.ts`（渗入点9 精确化）；`center_initial_zd/zg` 必须覆盖 1m/5m/15m 三周期。
- **v2.1**：Task 12 的 monkey ablation（真实信号 + monkey 退出）为必做，非可选。

---

## Part 3 · 验证机制细化：Walk-Forward + Monkey 基准（Task 12 展开）

> 本 Part 把 v2 Task 12 的两个稳健性验证机制（M5 monkey 基准 / M6 walk-forward）展开为完整可运行实现。两者均复用 Part 2 的 `run_backtest` + `compute_metrics`，**不改动 engine**。所有时间戳 timezone-aware UTC；`Signal` 接口以 Part 6 的最终定义为准。

### 3.0 设计哲学

| 机制 | 检验的问题 | 通过的含义 | 不通过的含义 |
|---|---|---|---|
| **Monkey 基准**（permutation test） | 入场时机是否携带**信息**？ | 信号优于随机噪声（p<0.05） | 信号≈随机，"缠论择时"无统计支撑 |
| **Walk-forward** | 表现是否跨 regime **稳健**？ | 多数时间窗口正收益 | 只在某段 regime 有效，泛化存疑 |

两者正交。**裁决规则：两个都过 → 策略有效；任一不过 → 结论降级**（见 §3.5）。

---

### 3.1 Monkey 基准（permutation test）

#### 3.1.1 原理

保留真实信号的数量，但把入场时机在合法 RTH 时段内**随机置换**，用相同 engine 跑 N 次，得到 monkey 的指标分布。真实策略指标在 monkey 分布中的**分位数**（percentile rank）即显著性。真实 sharpe 落在 monkey 分布的 ≥95 分位 → 显著优于随机（单尾 p<0.05）。

#### 3.1.2 退出规则匹配（关键设计 + 偏向声明）

真实策略用缠论结构退出（顶背驰/跌破中枢上沿），monkey 没有结构可用。为使比较有意义，monkey 退出采用：
- **固定 holding 时间退出**（holding = 真实信号 `holding_minutes` 的中位数）；
- 外加 engine 内置的止损 + N 天时间退出（`max_holding_days`，v2.1）。

**偏向声明（必须写进审核文档）**：这组对照**略微偏向真实策略**——真实策略的退出是"有信息的"，monkey 是"无信息的固定持有"。因此：
- 若真实策略 monkey 显著 → 结论**稳健**（即便退出占便宜，入场信息仍足以击败随机）；
- 若不显著 → 不能断言"无效"，但**不能宣称有效**。
- **缓解（v2.1 提为必做）**：必须额外跑一组 ablation「真实信号 + monkey 退出」分离入场/退出贡献（见 §3.4 Step 7）。原因：monkey 退出 holding 取自真实 trades 中位数（§3.1.3），是更强的信息泄露，仅靠"偏向声明"不足以化解。

#### 3.1.3 实现 `backtest/monkey.py`

```python
import numpy as np
import pandas as pd
from chanback.backtest.engine import run_backtest
from chanback.backtest.metrics import compute_metrics
from chanback.strategy.chanlun_strategy import Signal

NY = "America/New_York"
# v2.1：短线策略真实入场不限时刻（engine no_new_after_min 默认 None），monkey 同口径；保留参数供日内模式对照
DEFAULT_NO_NEW_AFTER_MIN = None


def _legal_entry_ts(bars: pd.DataFrame, no_new_after_min: int | None) -> np.ndarray:
    """合法入场时刻：RTH 内；no_new_after_min=None 则不限时刻（短线默认，与真实策略同口径）。"""
    ts_et = pd.to_datetime(bars["ts"]).dt.tz_convert(NY)
    if no_new_after_min is None:
        return bars["ts"].to_numpy()
    minutes = ts_et.dt.hour * 60 + ts_et.dt.minute
    return bars.loc[minutes < no_new_after_min, "ts"].to_numpy()


def _fixed_holding_exits(
    entries: list[Signal], bars: pd.DataFrame, holding_minutes: int
) -> list[Signal]:
    """给每个 monkey 入场配一个固定 holding 后的时间退出。"""
    ts_sorted = np.sort(bars["ts"].to_numpy())
    exits: list[Signal] = []
    for e in entries:
        target = e.ts + pd.Timedelta(minutes=holding_minutes)
        idx = np.searchsorted(ts_sorted, np.datetime64(target), side="left")
        if idx >= len(ts_sorted):
            continue  # 无后续 bar，靠 engine N 天时间退出兜底
        exit_ts = pd.Timestamp(ts_sorted[idx])
        exits.append(Signal("divergence_exit", exit_ts, 0.0, 0.0, "monkey_time_exit", (), "monkey"))
    return exits


def generate_monkey_signals(
    real_entries: list[Signal],
    bars: pd.DataFrame,
    rng: np.random.Generator,
    no_new_after_min: int | None = DEFAULT_NO_NEW_AFTER_MIN,
    stop_bps: int = 50,
) -> list[Signal]:
    """同数量、同合法时段、入场时机随机置换。stop = 入场 bar low − stop_bps（无信息止损）。"""
    n = len(real_entries)
    if n == 0:
        return []
    legal = _legal_entry_ts(bars, no_new_after_min)
    if len(legal) < n:
        raise ValueError(f"legal bars ({len(legal)}) < signals ({n})")
    chosen = rng.choice(legal, size=n, replace=False)
    bar_lookup = bars.set_index("ts")
    monkeys: list[Signal] = []
    for ts in chosen:
        ts = pd.Timestamp(ts)
        bar = bar_lookup.loc[ts]
        stop = float(bar["low"]) * (1 - stop_bps / 10000)
        # price_level=0 禁用结构退出；monkey 只比较随机入场 + 固定 holding + stop + N 天退出。
        monkeys.append(Signal("third_buy", ts, 0.0, stop, "monkey", (), "monkey"))
    return monkeys


def _percentile_rank(value: float, distribution: list[float]) -> float:
    """value 优于 distribution 中多少比例（单尾）。>=0.95 → p<0.05 显著。"""
    arr = np.asarray(distribution, dtype=float)
    return float(np.mean(arr < value))


def permutation_test(
    bars: pd.DataFrame,
    real_entries: list[Signal],
    real_exits: list[Signal],
    config: dict,
    n_permutations: int = 1000,
    seed: int = 42,
) -> dict:
    rng = np.random.default_rng(seed)
    holding = int(np.median([t.holding_minutes for t in _collect_trades(bars, real_entries, real_exits, config)] or [30]))

    real_res, real_m = _run(bars, real_entries, real_exits, config)

    sharpes, returns, pfs = [], [], []
    for _ in range(n_permutations):
        m_entries = generate_monkey_signals(real_entries, bars, rng)
        m_exits = _fixed_holding_exits(m_entries, bars, holding)
        _, m_m = _run(bars, m_entries, m_exits, config)
        sharpes.append(m_m["sharpe"])
        returns.append(m_m["total_return"])
        pfs.append(m_m["profit_factor"])

    return {
        "real_sharpe": real_m["sharpe"],
        "real_return": real_m["total_return"],
        "real_profit_factor": real_m["profit_factor"],
        "monkey_sharpe_mean": float(np.mean(sharpes)),
        "monkey_sharpe_p95": float(np.percentile(sharpes, 95)),
        "sharpe_percentile_rank": _percentile_rank(real_m["sharpe"], sharpes),
        "return_percentile_rank": _percentile_rank(real_m["total_return"], returns),
        "profit_factor_percentile_rank": _percentile_rank(real_m["profit_factor"], pfs),
        "significant_sharpe_at_5pct": _percentile_rank(real_m["sharpe"], sharpes) >= 0.95,
        "n_permutations": n_permutations,
        "seed": seed,
    }


def _collect_trades(bars, entries, exits, config):
    """跑一次拿 trades 用于 holding 中位数（避免循环依赖，单独抽出来）。"""
    res, _ = _run(bars, entries, exits, config)
    return res.trades


def _run(bars, entries, exits, config):
    """engine + metrics 的统一封装，monkey / walkforward 共用。"""
    init = config["portfolio"]["initial_cash"]
    res = run_backtest(
        bars, entries, exits,
        initial_cash=init,
        risk_per_trade=config["portfolio"]["risk_per_trade"],
        stop_buffer_bps=config["chanlun"]["stop_buffer_bps"],
        slippage_bps=config["costs"]["slippage_bps"],
        commission_per_share=config["costs"]["commission_per_share"],
        minimum_commission=config["costs"]["minimum_commission"],
        max_holding_days=config["chanlun"].get("max_holding_days", 3),
        gap_slip_bps=config["costs"].get("gap_slip_bps", 5),
        no_new_after_min=config.get("backtest", {}).get("no_new_after_min"),
        force_flat_min=config.get("backtest", {}).get("force_flat_min"),
    )
    return res, compute_metrics(res, bars, init)
```

#### 3.1.4 测试 `tests/backtest/test_monkey.py`

```python
import numpy as np
import pandas as pd
import pytest
from chanback.backtest.monkey import permutation_test, generate_monkey_signals, _percentile_rank
from chanback.strategy.chanlun_strategy import Signal

def _rising_bars(n=200):
    ts = pd.date_range("2024-01-02T14:30:00+00:00", periods=n, freq="min")
    close = np.linspace(100, 130, n) + np.sin(np.linspace(0, 8, n))  # 上升+波动
    return pd.DataFrame({
        "symbol":"TSLA","ts":ts,
        "open":close,"high":close+0.5,"low":close-0.5,"close":close,"volume":1000,
    })

def test_percentile_rank_basic():
    assert _percentile_rank(95, list(range(100))) == pytest.approx(0.95)
    assert _percentile_rank(50, list(range(100))) == pytest.approx(0.5)

def test_monkey_reproducible_with_seed():
    bars = _rising_bars()
    rng1 = np.random.default_rng(7); rng2 = np.random.default_rng(7)
    real = [Signal("third_buy", pd.Timestamp("2024-01-02T14:35:00+00:00"), 0.0, 99, "t", (), "system")]
    a = generate_monkey_signals(real, bars, rng1)
    b = generate_monkey_signals(real, bars, rng2)
    assert a[0].ts == b[0].ts  # 同 seed 必须同输出

def test_real_signal_beats_monkey_on_informative_data():
    """在确定性上升趋势里，低点入场信号应显著优于随机。"""
    bars = _rising_bars()
    # 真实信号：在前 20 根的低点入场（有信息）
    real = [Signal("third_buy", bars["ts"].iloc[i], 0.0,
                   float(bars["low"].iloc[i]) * 0.99, "real", (), "system") for i in (5, 10, 15)]
    config = {"portfolio":{"initial_cash":100000,"risk_per_trade":0.01},
              "chanlun":{"stop_buffer_bps":0},"costs":{"slippage_bps":0,"commission_per_share":0,"minimum_commission":0}}
    res = permutation_test(bars, real, [], config, n_permutations=200, seed=1)
    assert res["significant_sharpe_at_5pct"] is True  # 有信息 → 显著

def test_random_signal_not_significant():
    bars = _rising_bars()
    # 真实信号本身就是随机的 → 不应显著优于 monkey
    rng = np.random.default_rng(99)
    rand_ts = rng.choice(bars["ts"].to_numpy()[:50], size=5, replace=False)
    real = [Signal("third_buy", pd.Timestamp(t), 0.0, 98, "rand", (), "system") for t in rand_ts]
    config = {"portfolio":{"initial_cash":100000,"risk_per_trade":0.01},
              "chanlun":{"stop_buffer_bps":0},"costs":{"slippage_bps":0,"commission_per_share":0,"minimum_commission":0}}
    res = permutation_test(bars, real, [], config, n_permutations=200, seed=1)
    assert res["sharpe_percentile_rank"] < 0.95
```

#### 3.1.5 验收标准

- `n_permutations` 默认 1000；正式结论建议 5000–10000（降低 Monte Carlo 误差）。
- **单尾 p<0.05**（`sharpe_percentile_rank >= 0.95`）才算显著。
- 若对 sharpe/return/profit_factor **三个指标都做** monkey 检验，须 **Bonferroni 校正**：单尾显著性阈值应收紧为 `1 - 0.05/3 ≈ 0.9833`，或只预先指定一个主指标（推荐 sharpe）。

---

### 3.2 Walk-Forward

#### 3.2.1 原理（为什么复用全期结构仍无前视）

第一版**不做参数寻优**（v1 排除范围），所以 walk-forward 退化为"**滚动样本外评估**"：把全期切成连续不重叠的测试窗，每个窗口独立跑 engine+metrics，看表现的跨期一致性。

关键：缠论结构在**全期离线计算一次**（带 `confirm_ts`，Task 5），walk-forward 只在时间上切片。由于 `confirm_ts` 协议保证"每个结构元素只在它可被知道后才可见"，窗口切片**不引入额外前视**——engine 在每个测试窗内自然只消费该窗口内已确认的信号。这与 v2 的核心架构一致，无需每个窗口重算结构。

#### 3.2.2 实现 `backtest/walkforward.py`

```python
import numpy as np
import pandas as pd
from chanback.backtest.metrics import compute_metrics
from chanback.backtest.monkey import _run
from chanback.strategy.chanlun_strategy import Signal

NY = "America/New_York"


def _generate_windows(start: pd.Timestamp, end: pd.Timestamp,
                      test_months: int, step_months: int) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    windows: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    cur = start
    while cur < end:
        w_end = min(cur + pd.DateOffset(months=test_months), end)
        windows.append((cur, w_end))
        cur = cur + pd.DateOffset(months=step_months)
    return windows


def walk_forward(
    bars: pd.DataFrame,
    entries: list[Signal],
    exits: list[Signal],
    config: dict,
    test_months: int = 3,
    step_months: int = 3,
    min_bars_per_window: int = 100,
) -> list[dict]:
    bars = bars.sort_values("ts").reset_index(drop=True)
    start = pd.Timestamp(bars["ts"].iloc[0]).tz_convert(NY)
    end = pd.Timestamp(bars["ts"].iloc[-1]).tz_convert(NY)
    windows = _generate_windows(start, end, test_months, step_months)

    results: list[dict] = []
    for w_start, w_end in windows:
        mask = (bars["ts"] >= w_start) & (bars["ts"] < w_end)
        w_bars = bars.loc[mask]
        if len(w_bars) < min_bars_per_window:
            continue
        w_entries = [s for s in entries if w_start <= pd.Timestamp(s.ts) < w_end]
        w_exits = [s for s in exits if w_start <= pd.Timestamp(s.ts) < w_end]
        _, m = _run(w_bars, w_entries, w_exits, config)
        m["window_start"] = str(w_start)
        m["window_end"] = str(w_end)
        m["window_trade_count"] = len(w_entries)
        results.append(m)
    return results


def summarize_walk_forward(window_metrics: list[dict], positive_window_threshold: float = 0.6) -> dict:
    if not window_metrics:
        return {"n_windows": 0, "return_consistency": "fail", "reason": "no valid windows"}
    returns = [m["total_return"] for m in window_metrics]
    sharpes = [m["sharpe"] for m in window_metrics]
    dds = [m["max_drawdown"] for m in window_metrics]
    pos_pct = float(np.mean([r > 0 for r in returns]))
    return {
        "n_windows": len(window_metrics),
        "positive_return_windows": int(np.sum([r > 0 for r in returns])),
        "positive_return_pct": pos_pct,
        "median_return": float(np.median(returns)),
        "worst_window_return": float(np.min(returns)),
        "best_window_return": float(np.max(returns)),
        "median_sharpe": float(np.median(sharpes)),
        "worst_window_drawdown": float(np.min(dds)),
        "median_trade_count": float(np.median([m["window_trade_count"] for m in window_metrics])),
        "return_consistency": "pass" if pos_pct >= positive_window_threshold else "fail",
    }
```

#### 3.2.3 测试 `tests/backtest/test_walkforward.py`

```python
import numpy as np
import pandas as pd
from chanback.backtest.walkforward import walk_forward, summarize_walk_forward, _generate_windows

def test_window_count_matches_span():
    start = pd.Timestamp("2024-01-01T00:00:00+00:00")
    end = pd.Timestamp("2024-07-01T00:00:00+00:00")
    w = _generate_windows(start, end, test_months=2, step_months=2)
    assert len(w) == 3  # 6 个月 / 2 = 3 窗

def test_walk_forward_returns_per_window_metrics():
    bars = pd.DataFrame({
        "symbol":"TSLA",
        "ts": pd.date_range("2024-01-02T14:30:00+00:00", periods=600, freq="min"),
        "open":np.linspace(100,120,600),"high":np.linspace(101,121,600),
        "low":np.linspace(99,119,600),"close":np.linspace(100,120,600),"volume":1000,
    })
    config = {"portfolio":{"initial_cash":100000,"risk_per_trade":0.01},
              "chanlun":{"stop_buffer_bps":0},"costs":{"slippage_bps":0,"commission_per_share":0,"minimum_commission":0}}
    wf = walk_forward(bars, [], [], config, test_months=1, step_months=1, min_bars_per_window=10)
    assert len(wf) >= 1
    assert all("total_return" in m and "window_start" in m for m in wf)

def test_summarize_flags_inconsistency():
    metrics = [{"total_return": 0.1, "sharpe": 1.0, "max_drawdown": -0.05, "window_trade_count": 5},
               {"total_return": -0.1, "sharpe": -1.0, "max_drawdown": -0.15, "window_trade_count": 5},
               {"total_return": -0.05, "sharpe": -0.5, "max_drawdown": -0.1, "window_trade_count": 5}]
    s = summarize_walk_forward(metrics, positive_window_threshold=0.6)
    assert s["positive_return_pct"] < 0.6
    assert s["return_consistency"] == "fail"
```

#### 3.2.4 验收标准

- **默认配置**：`test_months=3, step_months=3`（不重叠），2020–2026 约 6.5 年 → ~26 个测试窗。
- **通过线**：`positive_return_pct >= 0.6` 且 `worst_window_drawdown > -0.25`（单窗最差回撤可控）。
- **红旗**：若 `positive_return_pct < 0.5`，或最差窗大幅差于中位数（说明某 regime 崩盘），判定"不稳"。

---

### 3.3 总裁决 `backtest/validation.py`

```python
def overall_verdict(monkey_result: dict, wf_summary: dict, oos_metrics: dict,
                    single_side_cost_bps: float) -> dict:
    checks = {}

    checks["monkey_significant"] = monkey_result["significant_sharpe_at_5pct"]
    checks["walk_forward_stable"] = wf_summary.get("return_consistency") == "pass"
    checks["oos_adequate"] = (
        oos_metrics["trade_count"] >= 30
        and oos_metrics["average_trade_bps"] > 2 * single_side_cost_bps
    )

    reasons = [
        f"monkey: {'显著' if checks['monkey_significant'] else '不显著'} "
        f"(sharpe percentile={monkey_result['sharpe_percentile_rank']:.2f})",
        f"walk-forward: {wf_summary.get('positive_return_pct', 0):.0%} 窗口正收益 → "
        f"{'稳' if checks['walk_forward_stable'] else '不稳'}",
        f"OOS: trade_count={oos_metrics['trade_count']}, "
        f"avg_bps={oos_metrics['average_trade_bps']:.1f} vs 阈值 {2*single_side_cost_bps:.1f}",
    ]
    verdict = "pass" if all(checks.values()) else "fail"
    return {"verdict": verdict, "checks": checks, "reasons": reasons}
```

**裁决矩阵**：

| monkey | walk-forward | OOS | 结论 |
|---|---|---|---|
| ✅ | ✅ | ✅ | **策略有效**（可进入第二阶段评估） |
| ✅ | ❌ | * | 显著但不稳 → 只在某 regime 有效，**不泛化** |
| ❌ | ✅ | * | 稳但不显著 → 系统性但**没跑赢随机**，缠论择时无统计支撑 |
| ❌ | ❌ | * | **无效** |
| * | * | ❌ | 频率/边际不足，**不可评价** |

---

### 3.4 集成到 Task 12（Step 细化）

- [ ] **Step 1**: fetch 真实 TSLA 数据（Task 9 的 `fetch-data`）
- [ ] **Step 2**: 跑全量回测 → `outputs/tsla_chanlun/full/`
- [ ] **Step 3**: 跑 monkey permutation test（`n_permutations=1000`，seed=42）→ `outputs/tsla_chanlun/monkey.json`
- [ ] **Step 4**: 跑 walk-forward（`test_months=3, step_months=3`）→ `outputs/tsla_chanlun/walkforward.csv` + `summary.json`
- [ ] **Step 5**: 样本内外时间切分（in: 2020–2023, oos: 2024–2026）→ `outputs/tsla_chanlun/in_sample/` + `out_of_sample/`
- [ ] **Step 6**: 调 `overall_verdict` → 写入审核文档结论
- [ ] **Step 7**: **（必做，v2.1）ablation：真实信号 + monkey 退出**，分离入场/退出贡献。原因：monkey 退出 holding 取自真实 trades 中位数（§3.1.3），是泄露给基准的真实策略统计量；必须用 ablation 量化入场 vs 退出各自贡献，否则 monkey 显著性结论不可信。
- [ ] **Step 8**: Commit

**审核文档（Task 13）新增字段**：
```markdown
## 稳健性审核
- monkey permutation: sharpe_percentile_rank=, significant=, n_permutations=
- walk-forward: n_windows=, positive_return_pct=, worst_window_return=, worst_window_drawdown=
- OOS: trade_count=, avg_trade_bps= vs 2×单边成本
- 总裁决: pass/fail，主要失败原因
```

---

### 3.5 陷阱与限制（必须知悉）

1. **退出规则偏向**：真实用结构退出、monkey 用固定 holding → 对照略偏真实策略。缓解：跑 §3.4 Step 7 的 ablation；若 ablation 显示入场贡献主导，结论更可信。
2. **不含参数寻优 + 参数冻结协议**：第一版 walk-forward 检验的是"**固定参数**的跨期稳定性"，不是"寻优参数的泛化"。**冻结协议（OOS 前必须执行）**：全部参数——含 `tolerance_bps`、`divergence_ratio`、`stop_buffer_bps`、`min_merged_bars_between_fractals`、`risk_per_trade`，**以及 v2.1 的 `max_holding_days`（N）与 `gap_slip_bps`**——必须在看到任何 2024+（OOS）数据**之前**定死并 commit。N（持仓周期）及其选择本身是额外的 researcher degree of freedom，尤须以先验确定（缠论短线经验 3–5 交易日），**不得看 OOS 数据反推**。若未来引入寻优，须改成真正的 train/test 滚动（训练窗选参、测试窗评估），且要防过拟合（参数搜索空间小 + 样本外报告）。
3. **Monte Carlo 误差**：`n_permutations=1000` 的 95 分位本身有误差；若 `sharpe_percentile_rank` 落在 0.93–0.97 边界带，**不可下定论**，需加到 5000–10000 重跑。
4. **多重检验**：若同时对 sharpe/return/profit_factor 做 monkey 检验，p 值要 Bonferroni 校正，或预先锁定单一主指标。
5. **monkey 的 stop 选择**：`stop = bar.low − 50bps` 是"无信息止损"，其松紧会影响 monkey 表现 → 须对 `stop_bps` 做**敏感性测试**（如 0/50/100bps），确认显著性结论不依赖这个任意选择。
6. **regime 依赖**：walk-forward 的 `positive_window_pct` 阈值 0.6 是经验值；TSLA 2020–2026 含多个极端 regime（疫情牛、2022 熊、AI 叙事），对任何日内策略都是高压测试。若策略在 2022 熊市窗口失效但其余窗口正收益，应在审核文档**按 regime 分解**而非只给总通过率。

---

## Part 4 · 未来函数审计模块 audit.py（Task 5 展开）—— 系统可信度的锚

> 本 Part 把 v2 Task 5 的 `audit.py` 从接口描述展开为完整可运行实现。**该模块是整个回测结论的信任根**：engine/metrics/monkey/walk-forward 的结论是否可信，全部依赖"系统无未来函数"这一前提，而该前提由 audit.py 验证。

### 4.0 为什么 audit 是锚，以及它**能/不能**保证什么

**能保证**：所有**已知形态**的未来函数渗入被排除。具体见 §4.2 的 12 类渗入点清单——每一类都有对应的审计断言。

**不能保证**：绝对无未来函数。未知的渗入方式（如某个 pandas 隐性行为、第三方库的非因果实现）audit 无法预见。因此：
- **audit 通过 ≠ 绝对无未来函数**，而是"已知模式全部排除"。
- audit.py 必须随新发现的渗入模式**持续扩充**（每发现一种，补一条审计 + 一条元验证测试）。

这是诚实的边界声明，必须写进 Task 13 审核文档。

---

### 4.1 confirm_ts 形式化规约（审计的唯一依据）

所有审计断言都基于以下规约。`confirm_ts(X)` := X 这个结构"最早可被一个不预知未来的观察者知道"的时刻。

| 结构 X | confirm_ts(X) 的定义 | 依据 |
|---|---|---|
| 1m Fractal（基于原始 bar i−1, i, i+1） | `ts(bar[i+1])` | 右侧 bar 收盘后分型才成立 |
| 1m 合并 Fractal（右侧为合并 bar） | 合并 bar 包含的**最后一根原始 bar** 的 ts | 合并 bar 在其最后一根原始 bar 收盘后才定型 |
| 5m/15m Fractal（基于 derived bar） | `bar_close_ts(右侧 derived bar)` | derived bar 收盘（= label + timeframe） |
| Pen（起点 a、终点 b） | `confirm_ts(b)` | 终点分型确认后笔才成立 |
| Center（前 3 笔 p1,p2,p3） | `confirm_ts(p3)` | 第 3 笔确认后中枢才成立；延伸不改此值 |
| Signal（evidence = [e1..en]） | `ts(s) = max(confirm_ts(e) for e in evidence)` | 信号在所有证据确认后才产生 |
| Trade fill | 要求 `fill_ts > confirm_ts(s)` | 信号产生后才能成交（严格大于） |

**边界规则**：
- `confirm_ts == now`：允许（结构在 now 这一刻刚可被知道）。
- `confirm_ts > now`：禁止（未来函数）。
- `fill_ts == confirm_ts`：禁止（成交必须在信号之后的 bar）。

---

### 4.2 未来函数渗入点清单（12 类，audit 项 = 此清单）

| # | 渗入点 | 典型错误 | 审计断言 |
|---|---|---|---|
| 1 | 分型提前使用 | pivot_ts 时刻引用分型 | `confirm_ts > pivot_ts`（严格） |
| 2 | 分型价格可见性 | pivot_ts 引用 mid.high | price 只在 confirm_ts 后可用 |
| 3 | 笔提前确认 | 终点未 confirm 就用笔 | `pen.confirm_ts == end.confirm_ts` |
| 4 | 中枢提前成型 | 第 3 笔未 confirm 用 zd/zg | `center.confirm_ts == p3.confirm_ts` |
| 5 | 中枢区间被延伸污染（S1） | 延伸改 zd/zg | `zd/zg == 前三笔确定值`，延伸只增 pen_count |
| 6 | 多周期时间错位（S3/S8） | 14:34 引用 14:30 的 5m bar 结构 | derived 结构 `confirm_ts >= bar_close_ts` |
| 7 | 背驰用未完成笔 | 当前笔发展中就比背驰 | 比较的两笔都已 confirm |
| 8 | 信号早于证据 | signal.ts < 某证据 confirm_ts | `signal.ts >= max(evidence.confirm_ts)` |
| 9 | 成交早于信号 | fill_ts <= signal.ts | `entry_ts > signal.ts`（严格） |
| 10 | 重采样 closed/label 与协议不一致 | right-closed 假装 left | `bar_close_ts == ts + timeframe` |
| 11 | MACD 口径不一致 | `.ewm(adjust=True)` 与在线递推口径不同 | 配置/实现强制 `adjust=False` |
| 12 | 合并 bar 事后被推翻 | 已确认分型被后续合并修改 | 合并 bar 的 high/low 单调（不被后续 bar 改写） |

---

### 4.3 数据结构权威定义（types.py 统一，消除字段歧义）

> **本节是 types.py 的最终权威定义**（v2.1）。其余 Part（§S1/§S2/§5.3/§6.1）引用的字段以此为准；多处不一致处以本节为准。审计要求所有结构暴露 `confirm_ts`、Signal 携带 `evidence`。

```python
# chanlun/types.py —— 权威定义（v2.1 统一）
from dataclasses import dataclass
from typing import Literal, Protocol, Tuple
import pandas as pd

FractalKind = Literal["top", "bottom"]
PenDirection = Literal["up", "down"]


class Confirmable(Protocol):
    """所有可被审计的结构必须实现：暴露 confirm_ts。"""
    @property
    def confirm_ts(self) -> pd.Timestamp: ...


@dataclass(frozen=True)
class Fractal(Confirmable):
    kind: FractalKind
    pivot_ts: pd.Timestamp            # 分型极值点的 bar ts
    confirm_ts: pd.Timestamp          # 右侧确认 bar 的 ts（1m）/ derived bar close ts（5m·15m）
    price: float                      # 极值价（顶=high，底=low）
    index: int                        # 在合并 bar 序列中的序号
    bar_close_ts: pd.Timestamp | None = None   # derived 周期才填，1m=None（渗入点6审计用）
    merged_from: tuple[int, ...] = ()           # 该分型涉及的合并 bar 原始索引（审计用）


@dataclass(frozen=True)
class Pen(Confirmable):
    start: Fractal
    end: Fractal
    direction: PenDirection
    low: float                        # min(start.price, end.price)
    high: float                       # max(start.price, end.price)
    start_confirm_ts: pd.Timestamp    # = start.confirm_ts
    end_confirm_ts: pd.Timestamp      # = end.confirm_ts
    macd_area: float                  # 笔区间内 |MACD histogram| 面积（背驰 power 唯一字段）

    @property
    def confirm_ts(self) -> pd.Timestamp:   # 笔在终点确认后成立
        return self.end_confirm_ts
    # 注：无独立 power 字段；macd_area 即背驰判据，统一口径（消除 v2 的 power/macd_area 歧义）


@dataclass(frozen=True)
class Center(Confirmable):
    start_ts: pd.Timestamp
    end_ts: pd.Timestamp
    zd: float                         # 中枢下沿（前三笔 max(low)，延伸不改）
    zg: float                         # 中枢上沿（前三笔 min(high)，延伸不改）
    pen_count: int                    # ≥3；延伸只增此值
    confirm_ts: pd.Timestamp          # = 第3笔 end_confirm_ts（中枢成立时刻）


@dataclass(frozen=True)
class Signal:
    kind: Literal["second_buy", "third_buy", "divergence_exit"]
    ts: pd.Timestamp                  # = max(e.confirm_ts)，信号产生时刻
    price_level: float                # engine 读作 structure_exit_level（结构退出线）
    stop_level: float                 # engine 读作 stop 基准（再减 stop_buffer）
    reason: str
    evidence: Tuple[Confirmable, ...] # 支撑本信号的全部结构（审计追链）
    source: Literal["strategy", "monkey", "system"] = "strategy"
```

**字段统一决议**（消除多处歧义）：
- 背驰 power：统一用 `Pen.macd_area`（§S2 的 `pen_power` 返回值赋给 `macd_area`；§divergence.py 读 `macd_area`）。**不再有独立 `power` 字段**。
- Pen 的 confirm：`end_confirm_ts` 为字段、`confirm_ts` 为 property 返回之；audit 的 `_confirm_ts` 优先读 property。
- Center.confirm_ts：构建时 = 第3笔 end_confirm_ts（§5.4 `build_centers_with_invariants` 已如此）。

**强制约束（在 4.4 实现）**：strategy 信号必须通过 `make_signal()` factory 生成，`evidence` 非空且 `source="strategy"`；monkey/系统信号 `source != "strategy"`，审计对其跳过证据链检查（但仍查时序）。

---

### 4.4 实现 `chanlun/audit.py`

```python
from dataclasses import dataclass, field
from typing import Literal, Sequence
import pandas as pd

from chanback.chanlun.types import Confirmable

AuditLevel = Literal["error", "warning"]


@dataclass(frozen=True)
class AuditFinding:
    level: AuditLevel
    category: str          # fractal | pen | center | signal | trade | multiframe | indicator
    element_id: str
    message: str
    expected: str | None = None
    actual: str | None = None


@dataclass(frozen=True)
class AuditReport:
    findings: list[AuditFinding] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return sum(1 for f in self.findings if f.level == "error")

    @property
    def warnings(self) -> int:
        return sum(1 for f in self.findings if f.level == "warning")

    @property
    def passed(self) -> bool:
        return self.errors == 0


def _confirm_ts(obj: Confirmable) -> pd.Timestamp:
    """统一读取 confirm_ts（容忍 Pen 用 end_confirm_ts 等历史字段名）。"""
    if hasattr(obj, "confirm_ts"):
        return obj.confirm_ts
    if hasattr(obj, "end_confirm_ts"):
        return obj.end_confirm_ts
    if hasattr(obj, "ts"):  # Signal
        return obj.ts
    raise TypeError(f"object {obj!r} exposes no confirm_ts")


# ---- 渗入点 1/2/12：分型 ----
def audit_fractals(fractals: Sequence, bars_1m: pd.DataFrame,
                   derived_bar_close_ts: dict | None = None) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    bar_ts = set(bars_1m["ts"]) if bars_1m is not None else set()
    for i, f in enumerate(fractals):
        # 渗入点 1：confirm_ts 必须 > pivot_ts（严格）
        if not (_confirm_ts(f) > f.pivot_ts):
            findings.append(AuditFinding("error", "fractal", f"f{i}",
                "confirm_ts must be strictly after pivot_ts",
                f"confirm_ts > pivot_ts", f"{_confirm_ts(f)} vs {f.pivot_ts}"))
        # 渗入点 6（derived）：优先读 Fractal.bar_close_ts；兼容旧版外部 map。
        close = getattr(f, "bar_close_ts", None)
        if close is None and derived_bar_close_ts is not None:
            close = derived_bar_close_ts.get(f.pivot_ts)
        if close is not None and _confirm_ts(f) < close:
            findings.append(AuditFinding("error", "fractal", f"f{i}",
                "derived-bar fractal confirm_ts must be >= bar_close_ts",
                f">= {close}", f"{_confirm_ts(f)}"))
        # sanity：confirm_ts 对应的 bar 存在
        if bar_ts and _confirm_ts(f) not in bar_ts:
            findings.append(AuditFinding("warning", "fractal", f"f{i}",
                "confirm_ts does not match any 1m bar ts (timezone/sync issue?)"))
    return findings


# ---- 渗入点 3/7：笔 ----
def audit_pens(pens: Sequence) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    for i, p in enumerate(pens):
        if _confirm_ts(p) != _confirm_ts(p.end):
            findings.append(AuditFinding("error", "pen", f"pen{i}",
                "pen.confirm_ts must equal end fractal confirm_ts"))
        if not (_confirm_ts(p) > _confirm_ts(p.start)):
            findings.append(AuditFinding("error", "pen", f"pen{i}",
                "pen end must confirm strictly after start"))
        # 方向一致性
        expected_dir = "up" if p.start.kind == "bottom" and p.end.kind == "top" else "down"
        if p.direction != expected_dir:
            findings.append(AuditFinding("error", "pen", f"pen{i}",
                "pen direction inconsistent with endpoint fractals",
                expected_dir, p.direction))
    return findings


# ---- 渗入点 4/5：中枢 ----
def audit_centers(centers: Sequence, expected_zd: dict | None = None,
                  expected_zg: dict | None = None) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    for i, c in enumerate(centers):
        key = id(c)  # 与 MultiFrameView.center_initial_zd/zg 使用同一对象身份，避免跨周期局部索引冲突
        if getattr(c, "pen_count", 0) < 3:
            findings.append(AuditFinding("error", "center", f"c{i}",
                "center must comprise >= 3 pens"))
        # 渗入点 5：延伸不应改 zd/zg（若调用方传入前三笔确定的基准值）
        if expected_zd is not None and key in expected_zd:
            if abs(c.zd - expected_zd[key]) > 1e-9:
                findings.append(AuditFinding("error", "center", f"c{i}",
                    "center zd changed during extension (S1 violation)",
                    f"{expected_zd[key]}", f"{c.zd}"))
        if expected_zg is not None and key in expected_zg:
            if abs(c.zg - expected_zg[key]) > 1e-9:
                findings.append(AuditFinding("error", "center", f"c{i}",
                    "center zg changed during extension (S1 violation)",
                    f"{expected_zg[key]}", f"{c.zg}"))
    return findings


# ---- 渗入点 7/8：信号（追证据链，核心）----
TRUST_SOURCES = {"monkey", "system"}  # 这些 source 跳过证据链，但仍查时序

def audit_signals(signals: Sequence) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    for i, s in enumerate(signals):
        sid = f"sig{i}@{s.ts}"
        source = getattr(s, "source", "strategy")
        evidence = getattr(s, "evidence", None)

        if source == "strategy":
            if not evidence:
                findings.append(AuditFinding("error", "signal", sid,
                    "strategy signal must carry non-empty evidence (unverifiable)"))
                continue
            # 渗入点 8：signal.ts >= max(evidence.confirm_ts)
            max_ev = max(_confirm_ts(e) for e in evidence)
            if s.ts < max_ev:
                findings.append(AuditFinding("error", "signal", sid,
                    "signal produced before its evidence confirmed (lookahead)",
                    f"ts >= {max_ev}", f"ts = {s.ts}"))
        # 渗入点 7：背驰类信号，比较的两笔都已 confirm（由 evidence 覆盖，此处不重复）
    return findings


# ---- 渗入点 9：成交（v2.1 精确化：关联到触发信号，entry_ts 严格 > signal.ts）----
def audit_trades(trades: Sequence, signals: Sequence) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    sig_by_ts = {s.ts: s for s in signals}
    for i, t in enumerate(trades):
        # 关联触发信号：Trade 必须记录 entry_signal_ts，并能在入场信号表中精确找到。
        trigger_ts = getattr(t, "entry_signal_ts", None)
        trigger = sig_by_ts.get(trigger_ts)
        if trigger is None:
            findings.append(AuditFinding("error", "trade", f"trade{i}",
                "trade entry_signal_ts has no matching entry signal"))
        else:
            # 渗入点 9 严格断言：entry_ts > trigger.ts（成交必须在触发信号之后的 bar）
            if not (t.entry_ts > trigger.ts):
                findings.append(AuditFinding("error", "trade", f"trade{i}",
                    "trade entry_ts must be strictly after its trigger signal ts",
                    f"entry_ts > {trigger.ts}", f"entry_ts = {t.entry_ts}"))
            if getattr(t, "entry_signal_kind", None) != trigger.kind:
                findings.append(AuditFinding("error", "trade", f"trade{i}",
                    "trade entry_signal_kind does not match trigger signal kind",
                    trigger.kind, getattr(t, "entry_signal_kind", None)))
        if hasattr(t, "exit_ts") and t.exit_ts < t.entry_ts:
            findings.append(AuditFinding("error", "trade", f"trade{i}",
                "exit_ts before entry_ts"))
    return findings


# ---- 渗入点 10/11：配置与实现一致性 ----
def audit_resample_config(closed: str, label: str, timeframe_min: int) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    if closed != "left" or label != "left":
        findings.append(AuditFinding("error", "multiframe", "resample",
            "resample must use closed=left,label=left to match confirm_ts protocol",
            "closed=left,label=left", f"closed={closed},label={label}"))
    return findings


def audit_indicator_config(macd_adjust: bool) -> list[AuditFinding]:
    findings: list[AuditFinding] = []
    if macd_adjust is not False:  # 渗入点 11
        findings.append(AuditFinding("error", "indicator", "macd",
            "MACD must use ewm(adjust=False) to match the online-recursive protocol",
            "adjust=False", f"adjust={macd_adjust}"))
    return findings


# ---- 总入口 ----
def run_full_audit(*, fractals=None, pens=None, centers=None, signals=None,
                   trades=None, bars_1m=None, derived_bar_close_ts=None,
                   resample_config=None, macd_adjust=None,
                   center_expected_zd=None, center_expected_zg=None) -> AuditReport:
    findings: list[AuditFinding] = []
    if fractals is not None:
        findings += audit_fractals(fractals, bars_1m, derived_bar_close_ts)
    if pens is not None:
        findings += audit_pens(pens)
    if centers is not None:
        findings += audit_centers(centers, center_expected_zd, center_expected_zg)
    if signals is not None:
        findings += audit_signals(signals)
    if trades is not None and signals is not None:
        findings += audit_trades(trades, signals)
    if resample_config is not None:
        findings += audit_resample_config(*resample_config)
    if macd_adjust is not None:
        findings += audit_indicator_config(macd_adjust)
    return AuditReport(findings=findings)


def assert_no_lookahead(**kwargs) -> AuditReport:
    """测试/CI 便捷断言：跑 full audit，有 error 直接抛。"""
    report = run_full_audit(**kwargs)
    if not report.passed:
        msgs = "\n".join(f"[{f.level}] {f.category}/{f.element_id}: {f.message}" for f in report.findings if f.level == "error")
        raise AssertionError(f"lookahead audit failed with {report.errors} error(s):\n{msgs}")
    return report
```

**Signal factory（强制 evidence）**——策略层唯一合法的造信号入口：

```python
# strategy/chanlun_strategy.py 内
def make_signal(kind, ts, price_level, stop_level, reason, evidence, source="strategy") -> Signal:
    if source == "strategy" and not evidence:
        raise ValueError("strategy signal must carry evidence for audit")
    return Signal(kind, ts, price_level, stop_level, reason, tuple(evidence), source)
```

---

### 4.5 测试 `tests/chanlun/test_audit.py`（含对抗性元验证）

测试分两类：**正向**（干净结构通过）+ **反向**（植入未来函数，audit 必须抓到）。反向测试是元验证——证明 audit 本身工作。

```python
import pandas as pd
import pytest
from dataclasses import dataclass
from chanback.chanlun import audit
from chanback.chanlun.audit import assert_no_lookahead

@dataclass(frozen=True)
class FakeFractal:
    kind: str
    pivot_ts: pd.Timestamp
    confirm_ts: pd.Timestamp
    price: float
    index: int = 0

@dataclass(frozen=True)
class FakePen:
    start: FakeFractal; end: FakeFractal; direction: str
    @property
    def confirm_ts(self): return self.end.confirm_ts

@dataclass(frozen=True)
class FakeSignal:
    kind: str; ts: pd.Timestamp; price_level: float; stop_level: float
    reason: str; evidence: tuple; source: str = "strategy"

@dataclass(frozen=True)
class FakeTrade:
    entry_ts: pd.Timestamp
    exit_ts: pd.Timestamp
    entry_signal_ts: pd.Timestamp
    entry_signal_kind: str

# ---------- 正向：干净结构通过 ----------
def test_clean_fractals_pass():
    f = FakeFractal("top", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                         pd.Timestamp("2024-01-02T14:32:00+00:00"), 100.0)
    rep = audit.audit_fractals([f], None)
    assert rep == []

def test_clean_signal_after_evidence_passes():
    ev = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"),
                          pd.Timestamp("2024-01-02T14:31:00+00:00"), 99.0)
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                     100.0, 98.0, "ok", (ev,))
    assert audit.audit_signals([sig]) == []

def test_trade_after_matching_entry_signal_passes():          # 渗入点 9 正向
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                     100.0, 98.0, "ok", (), "system")
    tr = FakeTrade(pd.Timestamp("2024-01-02T14:32:00+00:00"),
                   pd.Timestamp("2024-01-02T14:40:00+00:00"),
                   sig.ts, sig.kind)
    assert audit.audit_trades([tr], [sig]) == []

# ---------- 反向：植入未来函数，必须抓到（元验证）----------
def test_fractal_confirm_not_strictly_after_pivot_caught():   # 渗入点 1
    f = FakeFractal("top", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                         pd.Timestamp("2024-01-02T14:31:00+00:00"), 100.0)  # confirm == pivot
    findings = audit.audit_fractals([f], None)
    assert any(fl.level == "error" for fl in findings)

def test_signal_before_evidence_confirm_caught():             # 渗入点 8
    ev = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"),
                          pd.Timestamp("2024-01-02T14:35:00+00:00"), 99.0)  # 14:35 才确认
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:32:00+00:00"),  # 14:32 就出信号
                     100.0, 98.0, "lookahead", (ev,))
    findings = audit.audit_signals([sig])
    assert any("lookahead" in fl.message for fl in findings if fl.level == "error")

def test_strategy_signal_without_evidence_caught():           # 信任边界
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                     100.0, 98.0, "no-evidence", (), "strategy")
    findings = audit.audit_signals([sig])
    assert any("unverifiable" in fl.message for fl in findings)

def test_monkey_signal_skips_evidence_check_but_kept_in_timing():  # 白名单
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                     100.0, 98.0, "monkey", (), "monkey")
    assert audit.audit_signals([sig]) == []

def test_pen_confirm_not_equal_end_caught():                  # 渗入点 3
    s = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"), pd.Timestamp("2024-01-02T14:31:00+00:00"), 99.0)
    e = FakeFractal("top", pd.Timestamp("2024-01-02T14:35:00+00:00"), pd.Timestamp("2024-01-02T14:36:00+00:00"), 101.0)
    @dataclass(frozen=True)
    class BadPen:
        start: FakeFractal; end: FakeFractal; direction: str = "up"
        @property
        def confirm_ts(self): return pd.Timestamp("2024-01-02T14:32:00+00:00")  # 故意早于 end.confirm
    findings = audit.audit_pens([BadPen(s, e)])
    assert any(fl.level == "error" for fl in findings)

def test_macd_adjust_true_caught():                           # 渗入点 11
    findings = audit.audit_indicator_config(macd_adjust=True)
    assert any("online-recursive" in fl.message for fl in findings)

def test_resample_right_closed_caught():                      # 渗入点 10
    findings = audit.audit_resample_config(closed="right", label="left", timeframe_min=5)
    assert any(fl.level == "error" for fl in findings)

def test_assert_no_lookahead_raises_on_planted_future():
    ev = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"),
                          pd.Timestamp("2024-01-02T14:35:00+00:00"), 99.0)
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:32:00+00:00"), 100.0, 98.0, "x", (ev,))
    with pytest.raises(AssertionError, match="lookahead audit failed"):
        assert_no_lookahead(signals=[sig])

def test_trade_without_matching_entry_signal_caught():        # 渗入点 9 反向
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"),
                     100.0, 98.0, "ok", (), "system")
    tr = FakeTrade(pd.Timestamp("2024-01-02T14:32:00+00:00"),
                   pd.Timestamp("2024-01-02T14:40:00+00:00"),
                   pd.Timestamp("2024-01-02T14:30:00+00:00"), "third_buy")
    findings = audit.audit_trades([tr], [sig])
    assert any("matching entry signal" in fl.message for fl in findings)
```

**元验证覆盖矩阵**（每个渗入点至少一条反向测试）：

| 渗入点 | 反向测试 | 是否抓到 |
|---|---|---|
| 1 分型非严格确认 | `test_fractal_confirm_not_strictly_after_pivot_caught` | ✅ |
| 3 笔提前确认 | `test_pen_confirm_not_equal_end_caught` | ✅ |
| 5 中枢延伸污染 | `audit_centers` + expected_zd/zg | ✅ |
| 8 信号早于证据 | `test_signal_before_evidence_confirm_caught` | ✅ |
| 9 成交无法精确关联入场信号 | `test_trade_without_matching_entry_signal_caught` | ✅ |
| 10 重采样方向错 | `test_resample_right_closed_caught` | ✅ |
| 11 MACD 口径不一致 | `test_macd_adjust_true_caught` | ✅ |
| 信任边界 | `test_strategy_signal_without_evidence_caught` | ✅ |

> 剩余渗入点（2/4/6/7/12）的测试形态相同，实现时按此模式补齐。

---

### 4.6 集成：CI 门禁 + pipeline 内联

audit 不是"最后跑一次"的仪式，而是**每条 pipeline 运行的强制门禁**：

```python
# pipeline.py 内（Part 2 §F3 补丁）：engine 前审结构/信号，engine 后审成交
from chanback.chanlun.audit import run_full_audit

def run_pipeline(...):
    ...
    entries, exits = generate_signals(view, bars_1m, config)
    # ↓ 强制门禁 1：结构/信号审计不过，pipeline 直接抛错，不进 engine
    rep = run_full_audit(
        fractals=list(view.all_fractals()), pens=list(view.all_pens()), centers=list(view.all_centers()),
        signals=entries + exits, bars_1m=bars_1m,
        resample_config=("left", "left", 5),
        macd_adjust=False,
        center_expected_zd=view.center_initial_zd, center_expected_zg=view.center_initial_zg,
    )
    if not rep.passed:
        raise RuntimeError(f"pipeline aborted: {rep.errors} lookahead errors")
    result = run_backtest(bars_1m, entries, exits, ...)
    # ↓ 强制门禁 2：成交审计不过，回测结果不得写入报告/审核文档
    trade_rep = run_full_audit(trades=result.trades, signals=entries)
    if not trade_rep.passed:
        raise RuntimeError(f"pipeline aborted: {trade_rep.errors} trade timing errors")
    ...
```

CI 层面：`pytest tests/chanlun/test_audit.py` 必须全绿，且 **Task 12 的 monkey/walk-forward/OOS 每次运行都先过 audit**——audit 失败的回测结果禁止写入审核文档。

---

### 4.7 局限与陷阱

1. **完备性不可达**：audit 只覆盖**已知**渗入模式。任何依赖审计"通过 = 绝对干净"的结论都是过度信任。审核文档必须写明"已知模式全部排除"而非"无未来函数"。
2. **evidence 依赖策略诚实**：audit 追证据链，前提是 `Signal.evidence` 完整。`make_signal()` factory 强制 strategy 信号带 evidence，但**无法阻止策略代码绕过 factory 直接构造 Signal**。代码 review 须禁止裸构造。
3. **信任边界白名单**：monkey/system 信号跳过证据链检查。若有人误把 strategy 信号标 `source="monkey"` 绕过审计，audit 发现不了。缓解：CI grep 检查 `source="monkey"` 只出现在 monkey 模块。
4. **合并 bar confirm_ts 的精度**（渗入点 12）：合并 bar 由多根原始 bar 构成，其 confirm_ts = 最后一根原始 bar 的 ts。若实现里合并 bar 的 ts 取了首根，audit 需额外元数据（`merged_from`）才能正确校验。Task 3 的 `merged_from` 字段是为此服务的。
5. **时间戳精度与夏令时**：confirm_ts 比较要求所有时间戳同一时区（UTC）。ET→UTC 转换在夏令时切换日（每年 2 次）有 1 小时偏移，audit 的 `confirm_ts > pivot_ts` 在切换日可能误报。exchange-calendars 已处理交易日，但 audit 应对切换日单独加 fixture 测试。
6. **元验证是唯一防线**：audit 自身的 bug（漏检）只能靠 §4.5 的反向测试发现。**每新增一种渗入点认知，必须同时补一条审计函数 + 一条反向元验证测试**，否则审计的"已知模式覆盖"会随时间空洞化。

---

## Part 5 · 多周期结构编排 multiframe.py（Task 5 展开）—— audit 的数据来源

> 本 Part 展开 v2 Task 5 的 `multiframe.py`。它与 Part 4 的 `audit.py` 构成一对：multiframe 生成带 `confirm_ts` 的多周期结构并提供 `visible_at(ts)` 运行时闸门；audit 验证这些结构与信号证据链合规。**两者必须同时正确**，缺一则信任根失效。

### 5.0 角色定位

multiframe 解决一个问题：**在一个 1m 时刻，如何让策略层同时、正确地访问 1m/5m/15m 三个周期"已确认"的结构，而不引入未来函数？**

v2 的答案是「离线全量计算 + confirm_ts 过滤」：
- 三个周期各自**离线**跑完整 merge→fractal→pen→center 流水线（无在线增量，简单可审计）；
- 每个结构元素带 `confirm_ts`（依据 Part 4 §4.1 规约）；
- 策略层**只通过 `visible_at(ts)` 访问结构**，该方法用 bisect 过滤出 `confirm_ts <= ts` 的子集——这是运行时的防未来函数闸门。

三个周期各有**角色**（策略语义，非 multiframe 硬编码，但 multiframe 提供查询便利）：
- **15m**：regime（趋势/震荡）—— 决定能否做多；
- **5m**：center（中枢）—— 三买/二买的中枢锚；
- **1m**：entry trigger（分型/笔）—— 精确入场与退出。

### 5.1 离线全量计算协议

```
bars_1m ─┐
bars_5m ─┼─→ 对每个周期独立执行：
bars_15m ┘    merge_inclusions → detect_fractals(带 bar_close_ts)
              → build_pens → build_centers(返回前三笔基准 zd/zg)
              → TimeframeStructures(预排序 confirm_ts 索引)
                                              ↓
                              MultiFrameView(三周期 + 审计接口)
```

**关键不变量**：
- derived 周期（5m/15m）的 Fractal 带 `bar_close_ts`（来自 resample，Part 2 §S3），其 `confirm_ts >= bar_close_ts`；
- 1m Fractal 的 `bar_close_ts = None`（原始周期无需此字段）；
- 所有 `confirm_ts` 是 tz-aware UTC，落在 1m 时钟的整点上（5m bar 14:30–14:35 的 close = 14:35:00 UTC，天然对齐 1m）。

### 5.2 数据结构

```python
# chanlun/multiframe.py
from bisect import bisect_right
from dataclasses import dataclass, field
from typing import Iterator, Literal
import pandas as pd

from chanback.chanlun.types import Fractal, Pen, Center

Timeframe = Literal["1m", "5m", "15m"]


@dataclass(frozen=True)
class VisibleTF:
    """某周期在某个 ts 的可见结构子集（confirm_ts <= ts）。"""
    timeframe: Timeframe
    fractals: tuple[Fractal, ...]
    pens: tuple[Pen, ...]
    centers: tuple[Center, ...]

    @property
    def latest_center(self) -> Center | None:
        return self.centers[-1] if self.centers else None

    def latest_pen(self, direction: str | None = None) -> Pen | None:
        seq = self.pens if direction is None else [p for p in self.pens if p.direction == direction]
        return seq[-1] if seq else None


@dataclass(frozen=True)
class VisibleSnapshot:
    """visible_at(ts) 的返回：三周期可见结构的完整快照。"""
    ts: pd.Timestamp
    tf1m: VisibleTF
    tf5m: VisibleTF
    tf15m: VisibleTF

    def by_tf(self, tf: Timeframe) -> VisibleTF:
        return {"1m": self.tf1m, "5m": self.tf5m, "15m": self.tf15m}[tf]


@dataclass(frozen=True)
class TimeframeStructures:
    """单个周期的离线全量结构 + 预排序 confirm_ts 索引。"""
    timeframe: Timeframe
    fractals: tuple[Fractal, ...]
    pens: tuple[Pen, ...]
    centers: tuple[Center, ...]
    center_initial_zd: tuple[float, ...]   # 每个 center 前三笔确定的 zd（供 audit S1 检查）
    center_initial_zg: tuple[float, ...]
    # 预排序索引（不可变，供 bisect）
    _fractal_confirm: tuple[pd.Timestamp, ...] = field(default_factory=tuple)
    _pen_confirm: tuple[pd.Timestamp, ...] = field(default_factory=tuple)
    _center_confirm: tuple[pd.Timestamp, ...] = field(default_factory=tuple)

    def visible(self, ts: pd.Timestamp) -> VisibleTF:
        fi = bisect_right(self._fractal_confirm, ts)
        pi = bisect_right(self._pen_confirm, ts)
        ci = bisect_right(self._center_confirm, ts)
        return VisibleTF(
            self.timeframe,
            self.fractals[:fi], self.pens[:pi], self.centers[:ci],
        )
```

### 5.3 types 补充（Fractal.bar_close_ts，审计的前置字段）

Part 4 的 audit 检查渗入点 6（多周期时间错位）需要 derived Fractal 携带 `bar_close_ts`。统一在 types.py 给 Fractal 加可选字段：

```python
# chanlun/types.py（Fractal 增补）
@dataclass(frozen=True)
class Fractal:
    kind: FractalKind
    pivot_ts: pd.Timestamp
    confirm_ts: pd.Timestamp
    price: float
    index: int
    bar_close_ts: pd.Timestamp | None = None   # 新增：derived 周期填值，1m 为 None
```

audit 的渗入点 6 检查相应改为优先读字段（比外部 map 更自描述）：

```python
# chanlun/audit.py audit_fractals 内（Part 4 的改进版）
for i, f in enumerate(fractals):
    bct = getattr(f, "bar_close_ts", None)
    if bct is not None and f.confirm_ts < bct:
        findings.append(AuditFinding("error", "fractal", f"f{i}",
            "derived fractal confirm_ts must be >= bar_close_ts",
            f">= {bct}", f"{f.confirm_ts}"))
```

### 5.4 实现 `chanlun/multiframe.py`

```python
from chanback.chanlun.merge import merge_inclusions
from chanback.chanlun.fractal import detect_fractals
from chanback.chanlun.pen import build_pens
from chanback.chanlun.center import build_centers
from chanback.chanlun.types import Fractal, Pen, Center


def _extract_close_map(bars: pd.DataFrame) -> dict[pd.Timestamp, pd.Timestamp]:
    """derived bars 的 ts → bar_close_ts 映射（resample 已输出 bar_close_ts 列）。"""
    if "bar_close_ts" not in bars.columns:
        return {}
    return {pd.Timestamp(r.ts): pd.Timestamp(r.bar_close_ts) for r in bars.itertuples()}


def _build_timeframe(bars: pd.DataFrame, tf: Timeframe, config: dict) -> TimeframeStructures:
    close_map = _extract_close_map(bars)  # {} for 1m
    merged = merge_inclusions(bars)
    fractals = detect_fractals(merged, bar_close_ts_map=close_map)  # Fractal 带 bar_close_ts
    pens = build_pens(fractals, min_gap=config["min_merged_bars_between_fractals"])
    centers, init_zd, init_zg = build_centers_with_invariants(pens)
    return TimeframeStructures(
        timeframe=tf,
        fractals=tuple(fractals), pens=tuple(pens), centers=tuple(centers),
        center_initial_zd=tuple(init_zd), center_initial_zg=tuple(init_zg),
        _fractal_confirm=tuple(_confirm_ts(f) for f in fractals),
        _pen_confirm=tuple(_confirm_ts(p) for p in pens),
        _center_confirm=tuple(_confirm_ts(c) for c in centers),
    )


def _confirm_ts(obj) -> pd.Timestamp:
    if hasattr(obj, "confirm_ts"):
        return obj.confirm_ts
    if hasattr(obj, "end_confirm_ts"):
        return obj.end_confirm_ts
    raise TypeError(f"no confirm_ts on {obj!r}")


def build_centers_with_invariants(pens: list[Pen]) -> tuple[list[Center], list[float], list[float]]:
    """在 Part 2 §S1 build_centers 基础上，额外返回每个 center 前三笔确定的 zd/zg（供 audit S1）。"""
    centers: list[Center] = []
    init_zd: list[float] = []
    init_zg: list[float] = []
    i = 0
    while i + 2 < len(pens):
        window = pens[i:i+3]
        zd = max(p.low for p in window); zg = min(p.high for p in window)
        if zg > zd:
            end = i + 3
            while end < len(pens):
                nxt = pens[end]
                if nxt.low <= zg and nxt.high >= zd:
                    end += 1; continue
                break
            centers.append(Center(
                start_ts=window[0].start_confirm_ts, end_ts=pens[end-1].end_confirm_ts,
                zd=zd, zg=zg, pen_count=end - i,
                confirm_ts=_confirm_ts(window[2]),   # = 第3笔 confirm
            ))
            init_zd.append(zd); init_zg.append(zg)    # 前三笔基准（不变量）
            i = end
        else:
            i += 1
    return centers, init_zd, init_zg


@dataclass(frozen=True)
class MultiFrameView:
    tf1m: TimeframeStructures
    tf5m: TimeframeStructures
    tf15m: TimeframeStructures

    def visible_at(self, ts: pd.Timestamp) -> VisibleSnapshot:
        """运行时防未来函数闸门：只返回三周期中 confirm_ts <= ts 的结构。"""
        return VisibleSnapshot(
            ts=ts,
            tf1m=self.tf1m.visible(ts),
            tf5m=self.tf5m.visible(ts),
            tf15m=self.tf15m.visible(ts),
        )

    # ---- audit 契约（Part 4 run_full_audit 引用的属性）----
    def all_fractals(self) -> Iterator[Fractal]:
        yield from self.tf1m.fractals; yield from self.tf5m.fractals; yield from self.tf15m.fractals

    def all_pens(self) -> Iterator[Pen]:
        yield from self.tf1m.pens; yield from self.tf5m.pens; yield from self.tf15m.pens

    def all_centers(self) -> Iterator[Center]:
        yield from self.tf1m.centers; yield from self.tf5m.centers; yield from self.tf15m.centers

    @property
    def center_initial_zd(self) -> dict[int, float]:
        return {id(c): z for tfs in (self.tf1m, self.tf5m, self.tf15m)
                for c, z in zip(tfs.centers, tfs.center_initial_zd)}

    @property
    def center_initial_zg(self) -> dict[int, float]:
        return {id(c): z for tfs in (self.tf1m, self.tf5m, self.tf15m)
                for c, z in zip(tfs.centers, tfs.center_initial_zg)}


def build_multiframe_view(bars_1m: pd.DataFrame, bars_5m: pd.DataFrame,
                          bars_15m: pd.DataFrame, config: dict) -> MultiFrameView:
    return MultiFrameView(
        tf1m=_build_timeframe(bars_1m, "1m", config),
        tf5m=_build_timeframe(bars_5m, "5m", config),
        tf15m=_build_timeframe(bars_15m, "15m", config),
    )
```

### 5.5 策略查询 API（构造信号的 building block）

```python
def latest_center(view: MultiFrameView, tf: Timeframe, ts: pd.Timestamp) -> Center | None:
    return view.visible_at(ts).by_tf(tf).latest_center


def latest_pen(view: MultiFrameView, tf: Timeframe, ts: pd.Timestamp,
               direction: str | None = None) -> Pen | None:
    return view.visible_at(ts).by_tf(tf).latest_pen(direction)


def regime_at(view: MultiFrameView, ts: pd.Timestamp, close_price: float) -> str:
    """15m regime：基于最近可见 center 与 close 的关系（策略定义 §缠论信号定义）。"""
    snap = view.visible_at(ts)
    c = snap.tf15m.latest_center
    if c is None:
        return "unknown"
    if c.zd <= close_price <= c.zg:
        return "range"
    return "uptrend" if close_price > c.zg else "downtrend"
```

**用法示例（三买信号构造，配合 Part 6 的 detect_third_buy）**：

```python
def find_third_buy_signals(view: MultiFrameView, bars_1m: pd.DataFrame, config: dict) -> list[Signal]:
    signals = []
    for _, bar in bars_1m.iterrows():
        ts = pd.Timestamp(bar["ts"])
        snap = view.visible_at(ts)
        center5m = snap.tf5m.latest_center
        if center5m is None:
            continue
        breakout = next((p for p in reversed(snap.tf5m.pens)
                         if p.direction == "up" and p.end.price > center5m.zg), None)
        pullback = next((f for f in reversed(snap.tf1m.fractals) if f.kind == "bottom"), None)
        confirm = snap.tf1m.latest_pen(direction="up")
        if breakout is None or pullback is None or confirm is None:
            continue
        sig = detect_third_buy(
            center=center5m, breakout_pen=breakout, pullback_fractal=pullback,
            confirmation_pen=confirm, tolerance_bps=config["tolerance_bps"], ts=ts,
        )
        if sig is not None:
            signals.append(sig)
    return signals
```

### 5.6 测试 `tests/chanlun/test_multiframe.py`

```python
import pandas as pd
import pytest
from chanback.chanlun.multiframe import build_multiframe_view, latest_center, regime_at

def _make_bars(closes, tf_minutes, start="2024-01-02T14:30:00+00:00"):
    ts = pd.date_range(start, periods=len(closes), freq=f"{tf_minutes}min")
    return pd.DataFrame({
        "symbol":"TSLA","ts":ts,
        "open":closes,"high":[c+1 for c in closes],"low":[c-1 for c in closes],
        "close":closes,"volume":1000,
        "bar_close_ts": ts + pd.Timedelta(minutes=tf_minutes),  # derived 才有，1m 可缺
    })

def test_5m_structure_not_visible_before_bar_close():
    """渗入点 6 运行时验证：14:34（5m bar 未收盘）看不到基于 14:30 5m bar 的结构。"""
    closes_1m = [10,11,12,13,14, 15,16,17,18,19]   # 10 根 1m
    closes_5m = [12, 17]                            # 2 根 5m（14:30, 14:35）
    bars_1m = _make_bars(closes_1m, 1).drop(columns=["bar_close_ts"])
    bars_5m = _make_bars(closes_5m, 5)
    cfg = {"min_merged_bars_between_fractals": 1}
    view = build_multiframe_view(bars_1m, bars_5m, bars_5m, cfg)  # 15m 用同数据简化
    # 14:34 的 1m 时刻：5m 结构（基于 14:30 bar，confirm >= 14:35）应不可见
    snap_1434 = view.visible_at(pd.Timestamp("2024-01-02T14:34:00+00:00"))
    assert len(snap_1434.tf5m.fractals) == 0
    # 14:35（5m bar 收盘）后可见
    snap_1435 = view.visible_at(pd.Timestamp("2024-01-02T14:35:00+00:00"))
    # （具体数量取决于分型是否形成，关键是不抛错且与 14:34 不同）

def test_visible_at_is_monotonic():
    """visible_at 的可见结构数量随 ts 单调不减。"""
    bars = _make_bars([10,13,11,14,12,15,13,16,14,17], 1).drop(columns=["bar_close_ts"])
    view = build_multiframe_view(bars, bars.drop(columns=["bar_close_ts"]), bars.drop(columns=["bar_close_ts"]),
                                 {"min_merged_bars_between_fractals":1})
    counts = [len(view.visible_at(bars["ts"].iloc[i]).tf1m.fractals) for i in range(len(bars))]
    assert counts == sorted(counts)

def test_latest_center_returns_none_when_empty():
    bars = _make_bars([10,11], 1).drop(columns=["bar_close_ts"])
    view = build_multiframe_view(bars, bars, bars, {"min_merged_bars_between_fractals":1})
    assert latest_center(view, "5m", pd.Timestamp("2024-01-02T14:35:00+00:00")) is None

def test_regime_unknown_without_center():
    bars = _make_bars([10,11], 1).drop(columns=["bar_close_ts"])
    view = build_multiframe_view(bars, bars, bars, {"min_merged_bars_between_fractals":1})
    assert regime_at(view, pd.Timestamp("2024-01-02T14:31:00+00:00"), 10.5) == "unknown"
```

### 5.7 与 audit 的契约对照（两模块接口一致性）

| audit（Part 4）引用 | multiframe（本 Part）提供 | 说明 |
|---|---|---|
| `view.all_fractals()` | `MultiFrameView.all_fractals()` | 三周期全量 fractal |
| `view.all_pens()` | `MultiFrameView.all_pens()` | 三周期全量 pen |
| `view.all_centers()` | `MultiFrameView.all_centers()` | 三周期全量 center |
| `view.center_initial_zd/zg` | `MultiFrameView.center_initial_zd/zg` | S1 不变量（前三笔基准）|
| `derived_bar_close_ts`（Part 4 map 参数） | `Fractal.bar_close_ts` 字段（§5.3）| 改为字段更自描述，audit 读 `getattr(f, "bar_close_ts")` |

**集成点（pipeline 内）**：

```python
# pipeline.py（Part 2 §F3 + Part 4 §4.6 + 本 Part 联动）
view = build_multiframe_view(bars_1m, bars_5m, bars_15m, config["chanlun"])
entries, exits = generate_signals(view, bars_1m, config)  # 用 visible_at + 填 evidence
rep = run_full_audit(
    fractals=list(view.all_fractals()), pens=list(view.all_pens()),
    centers=list(view.all_centers()), signals=entries + exits,
    bars_1m=bars_1m, center_expected_zd=view.center_initial_zd,
    center_expected_zg=view.center_initial_zg,
)
if not rep.passed:
    raise RuntimeError(f"pipeline aborted: {rep.errors} lookahead errors")
result = run_backtest(bars_1m, entries, exits, ...)
trade_rep = run_full_audit(trades=result.trades, signals=entries)
if not trade_rep.passed:
    raise RuntimeError(f"pipeline aborted: {trade_rep.errors} trade timing errors")
```

### 5.8 性能考量

- `visible_at` 用 bisect，单次 O(log n)。但若策略**每根 1m bar**都调（如 regime 判断），62 万 bar × 3 周期 × O(log n) 仍可观。
- **优化路径（按需启用）**：
  1. **快照缓存**：对相同 ts 的重复 `visible_at` 调用缓存（ VisibleSnapshot frozen，可哈希键=ts）。
  2. **regime 增量**：15m center 变化频率远低于 1m bar，可按 5m/15m bar 边界更新 regime 而非每根 1m。
  3. **惰性 visible_at**：只在潜在信号点（1m 出现新分型/笔时）算完整 snapshot，其余 bar 只查 latest_center（单次 bisect）。
- **基准测试（Task 12 前置）**：全量 build_multiframe_view 在 62 万根 1m 上应在分钟级完成；若超 10 分钟，先优化 `merge_inclusions`（v1 用 `to_dict("records")` 逐行循环，改 vectorized 或 numba）。

### 5.9 陷阱与限制

1. **visible_at 不是强制闸门**：策略代码若绕过它直接读 `view.tf5m.fractals`（全量），会绕过运行时过滤。**缓解**：code review 禁止策略层直接访问 `tf*.fractals/pens/centers`，只允许通过 `visible_at` 或 `latest_*`。Part 4 的 audit 证据链是兜底（但依赖 evidence 诚实）。
2. **center_initial_zd/zg 的索引歧义**：audit 不能用 center 的全局/局部整数 index 作键，否则 5m/15m 的同编号 center 会冲突。§5.4 已改用 `id(center)` 作为同一次 audit 内的对象身份键；若未来需要可序列化审计结果，再升级为 `(timeframe, local_index)` 复合键。
3. **15m 数据稀疏**：15m 在 1 个交易日只有 26 根 bar，形成中枢需 ≥3 笔（≥9 根 15m bar ≈ 半个交易日）。日内 15m center 可能全天不成立 → regime 长期 "unknown"。策略需处理 unknown（默认空仓 or 回退 5m）。
4. **resample 的 bar_close_ts 必须先就绪**：multiframe 依赖 `bars_5m/15m` 带 `bar_close_ts` 列（Part 2 §S3）。若 resample 未输出此列，`_extract_close_map` 返回 `{}`，derived Fractal 的 bar_close_ts=None → audit 渗入点 6 检查失效。**必须在 Task 2 确保 resample 输出 bar_close_ts**。
5. **时区对齐**：5m bar_close_ts（14:35 ET = 18:35/19:35 UTC）必须与 1m bar 的 ts（UTC）同 tz。`visible_at` 的 bisect 比较 tz-aware Timestamp，混 tz 会抛错（这是好事——强制一致性）。

---

## Part 6 · 策略信号层 chanlun_strategy.py（Task 6 展开）—— 胶水层 + evidence 契约

> 本 Part 是 Task 6 的**权威实现**，取代 Part 1 中 Task 6 的概要描述。它给出三买/二买/顶背驰退出的完整实现，核心是 **evidence 填充契约**——它直接决定 Part 4 audit 能否工作。

### 6.0 角色定位

策略信号层把 multiframe 的 `VisibleSnapshot` 翻译成 `Signal`，是连接"结构识别"与"回测撮合"的胶水。它的两个硬约束：
1. **evidence 完整**：每个 signal 必须携带"做出该决策所依据的全部结构"——这是 audit 追链的前提；
2. **只通过 `visible_at` 取结构**：保证运行时无未来函数（Part 5 第一道闸门）。

### 6.1 Signal 完整定义 + make_signal factory（合并 Part 2/4/5 要求）

```python
# strategy/chanlun_strategy.py
from dataclasses import dataclass
from typing import Literal
import pandas as pd

from chanback.chanlun.types import Confirmable

SignalKind = Literal["second_buy", "third_buy", "divergence_exit"]


@dataclass(frozen=True)
class Signal:
    kind: SignalKind
    ts: pd.Timestamp
    price_level: float          # 结构退出触发线（三买=center.zg）
    stop_level: float           # 止损锚（三买=pullback 分型 price）
    reason: str
    evidence: tuple[Confirmable, ...]
    source: str = "strategy"    # "strategy" | "monkey" | "system"


def make_signal(kind: SignalKind, ts: pd.Timestamp, price_level: float,
                stop_level: float, reason: str,
                evidence: tuple[Confirmable, ...], source: str = "strategy") -> Signal:
    """策略层唯一合法的造信号入口。strategy 信号强制 evidence 非空（审计前提）。"""
    if source == "strategy" and not evidence:
        raise ValueError(f"strategy signal ({kind}) must carry non-empty evidence for audit")
    return Signal(kind, ts, price_level, stop_level, reason, tuple(evidence), source)
```

### 6.2 evidence 填充契约（本 Part 核心）

每种信号的 evidence 必须包含下表全部结构。**漏任一项 = audit 追链断裂 = 未来函数可能漏检**。

| 信号 kind | evidence 必含结构 | 每个结构的角色 |
|---|---|---|
| **third_buy** | `center(5m)`, `breakout_pen(5m)`, `pullback_fractal(1m)`, `confirm_pen(1m)` | 中枢上沿 zg 的来源 / 离开证明（终点>zg）/ 回抽低点 / 向上确认 |
| **second_buy** | `center(5m)` 或 regime 源, `prev_down_pen`, `curr_down_pen`, `bottom_fractal(1m)`, `confirm_pen(1m)` | 下沿锚 / 背驰比较对象×2 / 底分型 / 向上确认 |
| **divergence_exit** | `prev_up_pen`, `curr_up_pen` | 顶背驰比较对象×2 |

**强制约束（设计原则）**：信号函数**只接收结构对象，不接收裸数值**。例如三买用 `pullback_fractal: Fractal` 而非 `pullback_low: float`。这样 `evidence = 函数参数列表`，完整性由类型系统保证，无法遗漏。

### 6.3 三买完整实现（修 S4 + evidence）

```python
def detect_third_buy(
    center: Center,
    breakout_pen: Pen,
    pullback_fractal: Fractal,
    confirmation_pen: Pen,
    tolerance_bps: int,
    ts: pd.Timestamp,
) -> Signal | None:
    # S4 修复：必须已离开中枢（breakout 终点 > zg）
    if breakout_pen.end.price <= center.zg:
        return None
    # 回抽不破 zg*(1 - tol)
    if pullback_fractal.price < center.zg * (1 - tolerance_bps / 10000):
        return None
    # 向上确认笔
    if confirmation_pen.direction != "up":
        return None
    # 时序：必须是突破离开 → 回抽底分型 → 向上笔确认，不能复用突破前的底分型。
    if not (breakout_pen.end.pivot_ts < pullback_fractal.pivot_ts):
        return None
    if not (pullback_fractal.confirm_ts <= confirmation_pen.end_confirm_ts <= ts):
        return None
    # 时序：确认笔必须在 ts 前已确认（visible_at 已保证，双重校验）
    if confirmation_pen.end_confirm_ts > ts:
        return None
    return make_signal(
        kind="third_buy", ts=ts,
        price_level=center.zg,               # 结构退出线 = 中枢上沿
        stop_level=pullback_fractal.price,   # 止损锚 = 回抽底分型
        reason="breakout above zg + pullback held + 1m up-pen confirmed",
        evidence=(center, breakout_pen, pullback_fractal, confirmation_pen),
    )
```

### 6.4 二买完整实现（背驰 + regime 过滤）

```python
def detect_second_buy(
    center: Center | None,
    regime: str,
    prev_down_pen: Pen,
    curr_down_pen: Pen,
    bottom_fractal: Fractal,
    confirmation_pen: Pen,
    ratio: float,
    ts: pd.Timestamp,
) -> Signal | None:
    # regime 过滤：按顶层策略口径，uptrend 可二买；range 也允许二买；downtrend 禁止。
    if regime not in ("uptrend", "range"):
        return None
    # 背驰：curr 创新低 + MACD power 衰减
    if not (curr_down_pen.low < prev_down_pen.low):
        return None
    if not (curr_down_pen.macd_area < prev_down_pen.macd_area * ratio):
        return None
    # 底分型 + 向上确认
    if bottom_fractal.kind != "bottom":
        return None
    if confirmation_pen.direction != "up" or confirmation_pen.end_confirm_ts > ts:
        return None
    evidence = tuple(x for x in (center, prev_down_pen, curr_down_pen, bottom_fractal, confirmation_pen) if x is not None)
    return make_signal(
        kind="second_buy", ts=ts,
        # 二买结构退出线 = 止损锚（bottom_fractal.price），而非 center.zg。
        # engine 的 structure_exit 是"跌破 level"语义；二买入场在中枢下沿（背驰创新低），
        # 若退出线设为上沿 zg，bar_low<=zg 立即成立 → 入场即被秒退。设为止损锚使结构退出
        # redundant（止损在 elif 链中先触发），二买靠 止损 + N 天 time_flat + 顶背驰 退出。
        price_level=bottom_fractal.price,
        stop_level=bottom_fractal.price,
        reason=f"bullish divergence in {regime}",
        evidence=evidence,
    )
```

### 6.5 顶背驰退出实现（信号驱动，区别于 engine 内置退出）

```python
def detect_divergence_exit(
    prev_up_pen: Pen, curr_up_pen: Pen, ratio: float, ts: pd.Timestamp,
) -> Signal | None:
    # 顶背驰：curr 创新高 + power 衰减
    if not (curr_up_pen.high > prev_up_pen.high):
        return None
    if not (curr_up_pen.macd_area < prev_up_pen.macd_area * ratio):
        return None
    if curr_up_pen.end_confirm_ts > ts:
        return None
    return make_signal(
        kind="divergence_exit", ts=ts,
        price_level=curr_up_pen.high,
        stop_level=curr_up_pen.high,
        reason="bearish divergence at new high",
        evidence=(prev_up_pen, curr_up_pen),
    )
```

### 6.6 generate_signals 主循环（从 snapshot 提取结构 → 调 detect_*）

```python
def generate_signals(view: MultiFrameView, bars_1m: pd.DataFrame,
                     config: dict) -> tuple[list[Signal], list[Signal]]:
    cl = config["chanlun"]
    tol, ratio = cl["tolerance_bps"], cl["divergence_ratio"]
    entries: list[Signal] = []
    exits: list[Signal] = []

    for _, bar in bars_1m.iterrows():
        ts = pd.Timestamp(bar["ts"]); close = float(bar["close"])
        snap = view.visible_at(ts)

        # 入场：三买优先，同根 bar 只生成一个入场（避免 engine 多次入场）
        sig = _try_third_buy(snap, ts, close, tol)
        if sig is not None:
            entries.append(sig)
        else:
            sig = _try_second_buy(snap, ts, close, ratio)
            if sig is not None:
                entries.append(sig)

        # 退出：顶背驰独立扫描（engine 仅在持仓时按 ts 取用）
        sig = _try_divergence_exit(snap, ts, ratio)
        if sig is not None:
            exits.append(sig)

    return entries, exits


def _try_third_buy(snap: VisibleSnapshot, ts: pd.Timestamp, close: float, tol: int) -> Signal | None:
    # 顶层策略口径：三买只在 15m uptrend；range 仅允许二买。
    if _regime_from_snap(snap, close) != "uptrend":
        return None
    c5 = snap.tf5m.latest_center
    if c5 is None:
        return None
    breakout = next((p for p in reversed(snap.tf5m.pens)
                     if p.direction == "up" and p.end.price > c5.zg), None)
    if breakout is None:
        return None
    pullback = next((f for f in reversed(snap.tf1m.fractals) if f.kind == "bottom"), None)
    if pullback is None:
        return None
    confirm = snap.tf1m.latest_pen(direction="up")
    if confirm is None:
        return None
    return detect_third_buy(c5, breakout, pullback, confirm, tol, ts)


def _try_second_buy(snap: VisibleSnapshot, ts: pd.Timestamp,
                    close: float, ratio: float) -> Signal | None:
    c5 = snap.tf5m.latest_center
    regime = _regime_from_snap(snap, close)
    down_pens = [p for p in snap.tf1m.pens if p.direction == "down"]
    if len(down_pens) < 2:
        return None
    prev_down, curr_down = down_pens[-2], down_pens[-1]
    bottom = next((f for f in reversed(snap.tf1m.fractals) if f.kind == "bottom"), None)
    confirm = snap.tf1m.latest_pen(direction="up")
    if bottom is None or confirm is None:
        return None
    return detect_second_buy(c5, regime, prev_down, curr_down, bottom, confirm, ratio, ts)


def _try_divergence_exit(snap: VisibleSnapshot, ts: pd.Timestamp, ratio: float) -> Signal | None:
    up_pens = [p for p in snap.tf1m.pens if p.direction == "up"]
    if len(up_pens) < 2:
        return None
    prev_up, curr_up = up_pens[-2], up_pens[-1]
    return detect_divergence_exit(prev_up, curr_up, ratio, ts)


def _regime_from_snap(snap: VisibleSnapshot, close: float) -> str:
    c = snap.tf15m.latest_center
    if c is None:
        return "unknown"
    if c.zd <= close <= c.zg:
        return "range"
    return "uptrend" if close > c.zg else "downtrend"
```

### 6.7 engine 退出分工（哪些内置 / 哪些信号驱动）

与 Part 2 §F1 engine 对齐的退出职责划分：

| 退出类型 | 由谁处理 | 触发依据 |
|---|---|---|
| 止损 | **engine 内置** | 盘中 `min(stop, bar.open)`；跨交易日 gap down 时 `bar.open × gap_factor`；触发=bar.low≤stop |
| 结构退出（跌破中枢上沿） | **engine 内置** | 盘中 `min(structure_exit_level, bar.open)`；跨交易日 gap down 时 `bar.open × gap_factor`；触发=bar.low≤structure_exit_level |
| 顶背驰退出 | **策略生成 divergence_exit signal** | engine 按 `exit_by_ts[ts]` 查，持仓时触发，当根 close 成交 |
| 时间退出（N 天，v2.1） | **engine 内置** | 按 ET 交易日计数：`td_ordinal(cur) − td_ordinal(entry) ≥ max_holding_days`（取代 15:58） |

**简化声明**：**三买**的结构退出用**入场时锚定**的 zg（不随持仓中新 center 上移而更新）——第一版简化，避免持仓中重算结构，代价是退出线可能偏松。**二买不用 zg 结构退出**：其 `price_level` = 止损锚（`bottom_fractal.price`，见 §6.4）；二买入场在中枢下沿，`bar_low<=zg` 会立即秒退，故二买靠 止损 + N 天 time_flat + 顶背驰 退出。审核文档需分别记录两者口径。

### 6.8 测试 `tests/strategy/test_chanlun_strategy.py`

```python
import pandas as pd
import pytest
from chanback.chanlun.audit import audit_signals, assert_no_lookahead
from chanback.chanlun.types import Center, Fractal, Pen
from chanback.strategy.chanlun_strategy import (
    detect_third_buy, detect_second_buy, detect_divergence_exit, make_signal,
)

def _fr(kind, t, price, idx=0, confirm_offset=1):
    ts = pd.Timestamp(f"2024-01-02T14:{t:02d}:00+00:00")
    return Fractal(kind, ts, ts + pd.Timedelta(minutes=confirm_offset), price, idx)

def _pen(start, end, direction, macd_area=100.0):
    return Pen(start, end, direction,
               low=min(start.price, end.price), high=max(start.price, end.price),
               start_confirm_ts=start.confirm_ts, end_confirm_ts=end.confirm_ts,
               macd_area=macd_area)

# ---- 三买 ----
def test_third_buy_rejected_without_breakout():        # S4 修复验证
    center = Center(pd.Timestamp("2024-01-02T14:00:00+00:00"), pd.Timestamp("2024-01-02T14:20:00+00:00"),
                    zd=100, zg=110, pen_count=3, confirm_ts=pd.Timestamp("2024-01-02T14:20:00+00:00"))
    breakout = _pen(_fr("bottom", 25, 105), _fr("top", 30, 109), "up")  # 终点 109 <= zg 110，未离开
    pullback = _fr("bottom", 35, 108)
    confirm = _pen(_fr("bottom", 35, 108), _fr("top", 40, 112), "up")
    assert detect_third_buy(center, breakout, pullback, confirm, 5,
                            pd.Timestamp("2024-01-02T14:40:00+00:00")) is None

def test_third_buy_emits_with_complete_evidence():
    center = Center(pd.Timestamp("2024-01-02T14:00:00+00:00"), pd.Timestamp("2024-01-02T14:20:00+00:00"),
                    zd=100, zg=110, pen_count=3, confirm_ts=pd.Timestamp("2024-01-02T14:20:00+00:00"))
    breakout = _pen(_fr("bottom", 25, 105), _fr("top", 30, 115), "up")  # 终点 115 > zg，已离开
    pullback = _fr("bottom", 35, 111)                                     # 回抽 111 > 110*(1-0.0005)
    confirm = _pen(_fr("bottom", 35, 111), _fr("top", 40, 116), "up")
    ts = pd.Timestamp("2024-01-02T14:40:00+00:00")
    sig = detect_third_buy(center, breakout, pullback, confirm, 5, ts)
    assert sig is not None and sig.kind == "third_buy"
    assert sig.price_level == 110          # 结构退出线 = zg
    assert sig.stop_level == 111           # 止损锚 = 回抽分型
    assert set(sig.evidence) == {center, breakout, pullback, confirm}  # evidence 完整

def test_third_buy_signal_passes_audit():               # 端到端 audit 兼容
    center = Center(pd.Timestamp("2024-01-02T14:00:00+00:00"), pd.Timestamp("2024-01-02T14:20:00+00:00"),
                    zd=100, zg=110, pen_count=3, confirm_ts=pd.Timestamp("2024-01-02T14:20:00+00:00"))
    breakout = _pen(_fr("bottom", 25, 105), _fr("top", 30, 115), "up")
    pullback = _fr("bottom", 35, 111)
    confirm = _pen(_fr("bottom", 35, 111), _fr("top", 40, 116), "up")
    sig = detect_third_buy(center, breakout, pullback, confirm, 5, pd.Timestamp("2024-01-02T14:40:00+00:00"))
    assert audit_signals([sig]) == []                    # evidence 完整 → audit 通过

# ---- 二买 ----
def test_second_buy_rejected_in_downtrend():            # regime 过滤
    prev = _pen(_fr("top", 0, 120), _fr("bottom", 5, 100), "down", macd_area=100)
    curr = _pen(_fr("top", 10, 118), _fr("bottom", 15, 98), "down", macd_area=60)  # 新低 + power 衰减
    bottom = _fr("bottom", 15, 98)
    confirm = _pen(_fr("bottom", 15, 98), _fr("top", 20, 105), "up")
    assert detect_second_buy(None, "downtrend", prev, curr, bottom, confirm, 0.8,
                             pd.Timestamp("2024-01-02T14:20:00+00:00")) is None

def test_second_buy_requires_divergence():
    prev = _pen(_fr("top", 0, 120), _fr("bottom", 5, 100), "down", macd_area=100)
    curr = _pen(_fr("top", 10, 118), _fr("bottom", 15, 102), "down", macd_area=60)  # 未创新低
    bottom = _fr("bottom", 15, 102)
    confirm = _pen(_fr("bottom", 15, 102), _fr("top", 20, 108), "up")
    assert detect_second_buy(None, "uptrend", prev, curr, bottom, confirm, 0.8,
                             pd.Timestamp("2024-01-02T14:20:00+00:00")) is None

def test_second_buy_price_level_is_stop_anchor_not_zg():   # v2.1：二买退出线=止损锚，避免入场即秒退
    center = Center(pd.Timestamp("2024-01-02T14:00:00+00:00"), pd.Timestamp("2024-01-02T14:20:00+00:00"),
                    zd=100, zg=110, pen_count=3, confirm_ts=pd.Timestamp("2024-01-02T14:20:00+00:00"))
    prev = _pen(_fr("top", 0, 120), _fr("bottom", 5, 100), "down", macd_area=100)
    curr = _pen(_fr("top", 10, 118), _fr("bottom", 15, 98), "down", macd_area=60)  # 新低 + power 衰减
    bottom = _fr("bottom", 15, 98)
    confirm = _pen(_fr("bottom", 15, 98), _fr("top", 20, 105), "up")
    sig = detect_second_buy(center, "range", prev, curr, bottom, confirm, 0.8,
                            pd.Timestamp("2024-01-02T14:22:00+00:00"))
    assert sig is not None
    # 二买入场在下沿(98)；退出线必须=止损锚(98)，不得=上沿 zg(110)→否则 bar_low<=110 立即秒退
    assert sig.price_level == 98.0
    assert sig.price_level == sig.stop_level

# ---- 退出 ----
def test_divergence_exit_emits_on_bearish_divergence():
    prev = _pen(_fr("bottom", 0, 100), _fr("top", 5, 115), "up", macd_area=100)
    curr = _pen(_fr("bottom", 10, 108), _fr("top", 15, 118), "up", macd_area=55)    # 新高 + power 衰减
    sig = detect_divergence_exit(prev, curr, 0.8, pd.Timestamp("2024-01-02T14:15:00+00:00"))
    assert sig is not None and sig.kind == "divergence_exit"
    assert set(sig.evidence) == {prev, curr}

# ---- factory 约束 ----
def test_make_signal_rejects_strategy_without_evidence():
    with pytest.raises(ValueError, match="evidence"):
        make_signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100, 99, "x", (), "strategy")

def test_make_signal_allows_monkey_without_evidence():
    sig = make_signal("third_buy", pd.Timestamp("2024-01-02T14:30:00+00:00"), 100, 99, "monkey", (), "monkey")
    assert sig.source == "monkey"
```

### 6.9 陷阱与限制

1. **evidence 完整性是纪律，factory 是兜底**：`make_signal` 强制 strategy 信号带非空 evidence，但**无法阻止策略代码绕过 factory 直接构造 `Signal(...)`**（dataclass 不强制走 factory）。CI grep 须禁止 strategy 模块内出现裸 `Signal(`，只允许 `make_signal(`。
2. **同根 bar 单入场**：`generate_signals` 对三买/二买互斥（三买优先），避免 engine 在同一 bar 多次入场。若未来允许同根多信号，engine 的 sizing 要相应改（当前 `risk_per_trade` 假设单仓）。
3. **退出信号跨持仓生成**：顶背驰退出对所有出现顶背驰的时刻生成，engine 只在持仓时按 `exit_by_ts` 取用。这会产生大量"无关退出信号"（无持仓时的顶背驰），但性能可接受（每笔才一个候选）。若优化，可在 engine 返回持仓区间后只保留区间内的退出。
4. **regime 的 close 来源**：`_regime_from_snap` 用当前 bar 的 `close` 判 regime——close 在 bar 收盘时已知，不违规。但若误用 `next_bar.open` 判 regime 就是未来函数（audit 的 evidence 不含 bar，抓不到这个）。**纪律**：strategy 内禁止引用 `bars_1m` 的未来行，只用当前迭代 bar。
5. **背驰比较笔必须已 confirm**：`_try_second_buy` 从 `snap.tf1m.pens`（已 visible_at 过滤，confirm_ts <= ts）取倒数两根 down pen，保证已确认。若改成"当前发展中笔"比较就是未来函数——`visible_at` 已挡住这种可能（未 confirm 的笔不在 snap 里）。
6. **price_level/stop_level 的语义双重身份**：`price_level` 既是 audit 无关的"信号价"，又是 engine 的"结构退出线"；`stop_level` 既是"止损锚"，又被 engine 减 stop_buffer。命名歧义可能导致误用。建议实现时加注释明确：engine 读 `signal.price_level` 作 `structure_exit_level`，读 `signal.stop_level` 作 stop 基准。

---

*本 v2 plan 现含六部分：Part 0 摘要、Part 1 十三个 Task、Part 2 致命/严重问题代码骨架（F1–F5/S1–S3）、Part 3 walk-forward + monkey 验证机制、Part 4 未来函数审计模块（系统可信度锚）、Part 5 多周期结构编排 multiframe（audit 数据来源 + 运行时闸门）、Part 6 策略信号层（胶水层 + evidence 契约）。核心可信链 multiframe→audit→signals→engine→metrics→pipeline→验证 已全部细化到可运行骨架。执行时若某 Task 的实现与 Part 2–6 骨架偏离，需在 Task 13 审核文档中说明理由；任何回测结论的成立都以「multiframe 正确 + signals evidence 完整 + audit 通过 + **参数冻结（含 N / gap_slip）**」为前提。**v2.1 增补**：策略明确为 N 天短线（15m 定方向 / 1m·5m 回踩 / 纯多头 / 自有资金），engine 时间退出改 N 天、加 gap 止损滑点、加择时 B&H 基准与 regime 覆盖率诊断、audit 渗入点9 精确化、类型权威定义统一、monkey ablation 提为必做。*
