# ChanBack

ChanBack is a first-stage ChanLun backtesting system for TSLA short-swing research.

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
