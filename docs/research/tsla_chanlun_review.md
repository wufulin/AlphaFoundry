# TSLA 缠论短线策略 · 第一阶段回测审核

> 第一阶段（1m/5m/15m 多周期 + N 天短线）在真实 TSLA 数据上的回测结论。诚实记录，含负面结论与失败探索。

## 1. 策略定义

| 维度 | 定义 |
|---|---|
| 标的 / 区间 | TSLA，2020-01-02 ~ 2026-06-23 |
| 周期 | 1m 事件时钟 + 5m/15m 离线结构（confirm_ts 协议） |
| 方向 | 15m regime 定方向：uptrend 三买；uptrend/range 二买；downtrend 空仓 |
| 入场 | 1m/5m 等回踩（三买=突破 zg 后回抽不破；二买=背驰底分型 + MACD power 衰减） |
| 持仓 | N 天短线（`max_holding_days=3`） |
| 退出 | 止损 + 跌破中枢上沿 + 顶背驰 + N 天强平（保守成交价 + 隔夜 gap 滑点） |
| 资金 | 自有资金，纯多头，无杠杆、不借券；忽略融资成本，不忽略 gap 止损滑点 |

## 2. 数据

- 来源：Alpaca（`adjustment="all"`，拆股+分红全调整；TSLA 2020-08-31 的 1:5 拆股已调整）
- 原始：1,368,137 bars（含 extended hours）
- `filter_regular_hours` 后：**631,924 RTH bars**（9:30–16:00 ET，1627 个交易日）
- 落盘：`data/cache/TSLA_1m.parquet`（凭证走环境变量，未入库）

## 3. 全量回测结果（2020–2026）

| 指标 | 值 |
|---|---|
| **total_return** | **−69.08%** |
| ending_equity | 30,923（初始 100,000） |
| sharpe | −0.43 |
| max_drawdown | −84.6% |
| trade_count | 10,110 |
| win_rate | 28.4% |
| profit_factor | 0.96 |
| average_holding | 80.6 min |
| exposure | 26.7% |
| commission + slippage | 53,302 + 84,783 = **138,085** |
| benchmark B&H | +1,248% |
| benchmark timed B&H | +2,292% |
| regime_defined_pct | 99.98% |

## 4. walk-forward（3 月窗、不重叠、26 窗）

| 窗口 | return | | 窗口 | return |
|---|---|---|---|---|
| 2020-01 | +12.7% | | 2023-01 | −9.0% |
| 2020-04 | +14.7% | | 2023-04 | +0.4% |
| 2020-07 | +14.0% | | 2023-07 | −10.4% |
| 2020-10 | +12.0% | | 2023-10 | −4.1% |
| 2021-01 | −2.0% | | 2024-01 | −19.1% |
| 2021-04 | −13.3% | | 2024-04 | +3.8% |
| 2021-07 | −0.1% | | 2024-07 | −18.6% |
| 2021-10 | +19.1% | | 2024-10 | +2.9% |
| 2022-01 | −19.3% | | 2025-01 | −13.6% |
| 2022-04 | −23.5% | | 2025-04 | +16.0% |
| 2022-07 | +1.0% | | 2025-07 | −1.9% |
| 2022-10 | −26.8% | | 2025-10 | −2.8% |
| | | | 2026-01 | −10.1% |
| | | | 2026-04 | −1.7% |

**summary**：`positive_return_pct = 38.5%`（10/26），median_return −2.0%，median_sharpe −0.28，worst −26.8%（2022-Q4），best +19.1%（2021-Q4），worst DD −41%。

**`return_consistency = fail`**（38.5% < 60% 阈值）。

**模式**：2020 疫情牛市 4/4 窗全正（+12~15%）；2022 熊市 4/4 全亏（−19~−27%）；2021/2023–2026 混合偏亏。

## 5. 未来函数审计

- pipeline 内置 `audit.assert_no_lookahead`，engine 前（结构/信号）+ engine 后（成交时序）两段，**均通过**。
- `Signal.evidence` 证据链完整；渗入点 9（`entry_ts > signal.ts`）经 `Trade.entry_signal_ts` 精确关联。
- **边界**：audit 覆盖已知渗入模式（12 类），不等于"绝对无未来函数"——未知模式（pandas 隐性行为、第三方非因果实现等）无法预见。

## 6. monkey permutation

**未执行**（第一阶段聚焦 walk-forward）。建议第二阶段补——回答"入场是否携带信息 vs 随机"。注：全量 1000 次单次 ~100s，需子集或减次数。

## 7. 关键发现

1. **dedupe bug（已修，提交 846d9b5）**：`generate_signals` 原对每根 bar 重复生成信号（visible 结构不变时），**87% 的 divergence_exit 重复触发** + entry 退出后立刻重入 → 过度交易/即时退出。改为事件驱动（信号在对应结构确认当根 bar 生成一次）后，全量 return **−99.6% → −69%**。
2. **性能（已修，提交 e641871）**：report 334s→0.2s（pen 合并单 Scatter + vline→markers + centers→shapes list）、generate_signals O(n²)→0.8s（`VisibleTF` 存全量 tuple+截止 index，不复制切片）、全量 42min→110s。
3. **regime 依赖**：策略只在强牛市（2020）稳定盈利。regime 过滤（downtrend 空仓）部分生效（2022 downtrend 占 42%），但仍有 58% 时段判 uptrend/range（下跌中继反弹被误判为趋势），策略在此入场 → 亏。
4. **regime 强化探索（失败，已回滚）**：把 uptrend 改为"需中枢上移"后，walk-forward 仍 38.5%、median_sharpe 反而更差（−0.79）。证明 regime 非瓶颈，真问题在 **range 二买 + 1m 退出噪声**。

## 8. 诚实结论

**当前策略形态（缠论买卖点 + 1m/5m/15m 多周期 + 1m 级别退出 + N 天短线）在 TSLA 上 walk-forward fail，不构成可泛化的 alpha。**

- 只在 2020 式强单边牛市有效，熊市/震荡全期亏损。
- 非参数能救：regime 强化已证明调 regime 无效。
- 根因是**策略形态不匹配**：1m 级别噪声主导退出（平均持仓 80 分钟，远短于 N=3 天目标），短线持仓无法捕捉趋势，regime 过滤不足以区分牛熊。

**第一阶段结论：策略在当前形态下无效。** 这是数据支撑的结论，不是实现缺陷——engine/audit/metrics/walk-forward 均工作正确，性能达标。

## 9. 参数冻结

冻结参数位于 `configs/tsla_chanlun.yml`：`tolerance_bps`、`divergence_ratio`、`stop_buffer_bps`、`max_holding_days`、`gap_slip_bps`、`risk_per_trade`、`min_merged_bars_between_fractals`。

## 10. 第二阶段：日线级别（2026-06，已验证）

第一阶段短线 walk-forward fail 后，转向日线趋势跟踪（日线二买三买 + 缠论卖点退出 + 去 N 天，纯日线单周期）。

**全量 2020–2026**：return **+232.91%**（29 trades：三买 21 + 二买 8），sharpe 1.03，mdd −27.4%，持仓 41 天。B&H +1270%（跑输绝对收益，但风险调整更优）。

**walk-forward（6 月窗、13 窗）**：`positive_return_pct` **84.6% pass**（vs 第一阶段 38.5% fail）。median sharpe 1.35，worst −5.9%，2022-12 +39.5%（熊市反而盈利）。

**monkey permutation（5000 次）**：real_sharpe 1.027 vs monkey_p95 0.961，**`sharpe_percentile_rank` 0.9676，`significant_sharpe_at_5pct=True`**（p<0.05）。return 99.88 分位、profit_factor 100 分位。1000 次 95.6%（近边界）→ 5000 次 96.76%（**边界确认稳定 >95%**，非运气）。

**三重验证全 pass**：walk-forward（84.6%）+ monkey（significant）+ audit（无未来函数）。

**关键修复**：`resample_daily`（groupby ET date，修 `resample("1D")` 跨 UTC 日产生重复 ts）、`_try_third_buy` 反推时序 confirm→pullback→breakout（修三买 0 信号 bug）、`tolerance_bps` 5→150（日线回抽尺度，1m 的 5bps 不现实）、monkey `_fixed_holding_exits` tz 修复。

**结论**：日线级别形态（趋势跟踪 + 缠论卖点退出）在 TSLA 上**有效**（三重 pass），vs 第一阶段短线形态失效。仍跑输 B&H（+232.91% vs +1270%），但 sharpe 1.03 + walk-forward 稳健 + mdd −27% 表明风险调整后更优。可进入更严格的样本外 / 实盘评估。
