import numpy as np
import pandas as pd
import pytest

from chanback.backtest.monkey import _percentile_rank, generate_monkey_signals
from chanback.strategy.chanlun_strategy import make_signal


def _bars(n=60):
    ts = pd.date_range("2024-01-02T14:30:00+00:00", periods=n, freq="min")
    close = np.linspace(100, 110, n)
    return pd.DataFrame({"symbol": "TSLA", "ts": ts, "open": close, "high": close + 1, "low": close - 1, "close": close, "volume": 1})


def test_percentile_rank_basic():
    assert _percentile_rank(95, list(range(100))) == pytest.approx(0.95)


def test_monkey_reproducible_with_seed():
    real = [make_signal("third_buy", pd.Timestamp("2024-01-02T14:35:00+00:00"), 0, 99, "real", (), "system")]
    a = generate_monkey_signals(real, _bars(), np.random.default_rng(7))
    b = generate_monkey_signals(real, _bars(), np.random.default_rng(7))

    assert a[0].ts == b[0].ts
    assert a[0].source == "monkey"
