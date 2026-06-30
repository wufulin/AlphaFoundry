from pathlib import Path

import pandas as pd
from typer.testing import CliRunner

from chanback.cli import app
from chanback.data.providers import CsvProvider


def test_csv_provider_normalizes_fixture(tmp_path: Path):
    src = tmp_path / "bars.csv"
    pd.DataFrame(
        {"symbol": ["TSLA"], "ts": ["2024-01-02T14:30:00+00:00"], "open": [1], "high": [2], "low": [0.5], "close": [1.5], "volume": [10]}
    ).to_csv(src, index=False)

    out = CsvProvider(src).fetch_bars("TSLA", None, None)

    assert list(out.columns) == ["symbol", "ts", "open", "high", "low", "close", "volume", "source", "adjusted"]
    assert out.iloc[0]["adjusted"] is True


def test_csv_provider_filters_timezone_aware_parquet_with_string_bounds(tmp_path: Path):
    src = tmp_path / "bars.parquet"
    pd.DataFrame(
        {
            "symbol": ["TSLA", "TSLA", "TSLA"],
            "ts": pd.to_datetime(["2024-01-01T21:00:00Z", "2024-01-02T21:00:00Z", "2024-01-03T21:00:00Z"], utc=True),
            "open": [1, 2, 3],
            "high": [1, 2, 3],
            "low": [1, 2, 3],
            "close": [1, 2, 3],
            "volume": [10, 20, 30],
        }
    ).to_parquet(src)

    out = CsvProvider(src).fetch_bars("TSLA", "2024-01-02", "2024-01-03")

    assert out["close"].tolist() == [2]


def test_fetch_data_cli_csv_roundtrip(tmp_path: Path):
    src = tmp_path / "bars.csv"
    dst = tmp_path / "out.parquet"
    pd.DataFrame(
        {"symbol": ["TSLA"], "ts": ["2024-01-02T14:30:00+00:00"], "open": [1], "high": [2], "low": [0.5], "close": [1.5], "volume": [10]}
    ).to_csv(src, index=False)

    res = CliRunner().invoke(app, ["fetch-data", "--provider", "csv", "--symbol", "TSLA", "--input", str(src), "--out", str(dst)])

    assert res.exit_code == 0
    assert dst.exists()
