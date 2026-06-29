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
