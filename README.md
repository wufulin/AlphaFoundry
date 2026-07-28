# ChanBack

ChanBack is a TSLA research backtesting project. It includes the original ChanLun pipeline and a separate Backtrader Bollinger breakout research pipeline.

The system uses 1-minute bars as the only event clock, builds 5-minute and 15-minute structures offline with explicit `confirm_ts`, audits evidence chains for lookahead, and runs a pure-long, cash-only backtest with N-day time exits.

## Quick Start

```sh
uv sync --extra dev
uv run pytest
```

## CLI

```sh
chanback fetch-data --provider csv --symbol TSLA --input data/cache/TSLA_1m.parquet --out data/cache/TSLA_1m.parquet
chanback run-backtest --input data/cache/TSLA_1m.parquet --symbol TSLA --out outputs/tsla_chanlun
```

Network providers require their optional extras and API credentials.

## Backtrader Bollinger TSLA Research

The Backtrader path uses Alpaca Markets data or an Alpaca cache file. It does not use yfinance, akshare, tushare, or other market data sources.

```sh
export APCA_API_KEY_ID=<your_key_id>
export APCA_API_SECRET_KEY=<your_secret_key>

chanback run-backtrader-bollinger \
  --symbol TSLA \
  --start 2015-01-01 \
  --end 2026-06-29 \
  --provider alpaca \
  --cache data/cache/TSLA_1m.parquet \
  --out outputs/tsla_backtrader_bollinger \
  --config configs/tsla_backtrader_bollinger.yml
```

For offline reproducibility after caching Alpaca data:

```sh
chanback run-backtrader-bollinger \
  --input data/cache/TSLA_1m.parquet \
  --symbol TSLA \
  --out outputs/tsla_backtrader_bollinger \
  --config configs/tsla_backtrader_bollinger.yml
```

The report records symbol, date range, timeframe, Alpaca data source/cache path, adjustment, RTH filtering, costs, slippage, optimized parameters, split performance, benchmark comparison, trades, signals, equity, and drawdown.

Parameter selection uses only the `train` and `validation` splits. The evaluator
aligns strategy and TSLA daily returns and reports full-investment active
Information Ratio, market beta, beta-adjusted annualized alpha, beta-adjusted
Information Ratio, and volatility-matched excess return. The volatility-matched
view remains a separate confirmation instead of being collapsed into the
beta-adjusted view. Selection applies hard
constraints before a dimensionless cross-development-fold robustness ranking;
`test` and `forward` remain excluded until the parameters are frozen.

The output also includes `cost_sensitivity.csv` for the configured slippage
scenarios and a `long_only` ablation derived from the same selected parameters.
The evaluation decision is documented in
`docs/adr/0001-beta-adjusted-development-ranking.md`.

## Controlled Factor Experiment

Stage two freezes the stage-one Bollinger parameters and evaluates a static
whitelist of direction, trend, and volume-confirmation profiles. It does not use
an LLM or accept generated formulas.

```sh
chanback run-backtrader-bollinger-factors \
  --input data/cache/TSLA_1d.parquet \
  --symbol TSLA \
  --out outputs/tsla_backtrader_bollinger_factors \
  --config configs/tsla_backtrader_bollinger.yml
```

Only train and validation participate in selection. After the profile is
frozen, the command writes selected-versus-baseline test/forward metrics,
incremental evidence, cost sensitivity, trades, signals, and `report.md`.
The control protocol is documented in
`docs/adr/0002-controlled-factor-whitelist.md`.

## Research Governance

Stage three adds a locked research protocol before any LLM integration. The
factor command now enforces candidate and hypothesis budgets, tests paired
development-period incremental returns with a moving-block bootstrap, and applies
Holm-Bonferroni familywise correction before revealing holdouts. The command must
run the exact seven-profile registered family; a YAML subset is rejected rather
than treated as a smaller statistical family.

```sh
chanback run-backtrader-bollinger-factors \
  --input data/cache/TSLA_1d.parquet \
  --symbol TSLA \
  --out outputs/tsla_backtrader_bollinger_stage3 \
  --ledger outputs/research_ledger/backtrader_bollinger_factors.jsonl \
  --config configs/tsla_backtrader_bollinger.yml
```

The append-only JSONL ledger locks the candidate family for a development-data
fingerprint and a hash of the complete statistical protocol. Input rows are
canonicalized before fingerprinting. Exact reruns are replications and do not
consume a second search budget; candidate, configuration, or protocol drift is
rejected. Holdout metrics are deliberately omitted from ledger events. The
decision is documented
in `docs/adr/0003-factor-research-governance.md`.

## LLM Hypothesis Discovery

Stage four uses an LLM for structured proposal and reflection only. Protocol
`stage4-v2` reads the canonical redacted stage-three ledger, never market data
or holdout metrics, and accepts only registered non-Bollinger concept codes.
LLM responses contain no implementation narrative, formula, threshold, or
numeric parameter. The deterministic validator resolves code-owned descriptions,
reopens the canonical source ledger, blocks response shopping, and never
authorizes a backtest.

```sh
chanback prepare-backtrader-factor-discovery \
  --out outputs/tsla_factor_hypothesis_discovery/preparation

chanback prepare-backtrader-factor-reflection \
  --proposal docs/research/tsla_stage4_llm_proposal.json \
  --out outputs/tsla_factor_hypothesis_discovery/reflection

chanback register-backtrader-factor-discovery \
  --proposal docs/research/tsla_stage4_llm_proposal.json \
  --reflection docs/research/tsla_stage4_llm_reflection.json \
  --out outputs/tsla_factor_hypothesis_discovery/registered
```

The source and discovery ledgers are fixed to
`outputs/research_ledger/backtrader_bollinger_factors.jsonl` and
`outputs/research_ledger/backtrader_factor_hypotheses.jsonl`; neither CLI nor
public Python APIs accept alternate paths. Registered batches remain
`pending_human_review` with `backtest_authorized=false`,
`statistical_budget_consumed=false`, and `holdout_accessed=false`. The first
auditable run is tracked in `docs/research/tsla_stage4_llm_proposal.json`,
`docs/research/tsla_stage4_llm_reflection.json`, and
`docs/research/tsla_stage4_llm_batch.json`. See
`docs/adr/0004-llm-hypothesis-discovery.md`.
