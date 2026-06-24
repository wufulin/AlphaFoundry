from dataclasses import dataclass

import pandas as pd
import pytest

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
class FakeSignal:
    kind: str
    ts: pd.Timestamp
    price_level: float
    stop_level: float
    reason: str
    evidence: tuple
    source: str = "strategy"


@dataclass(frozen=True)
class FakeTrade:
    entry_ts: pd.Timestamp
    exit_ts: pd.Timestamp
    entry_signal_ts: pd.Timestamp
    entry_signal_kind: str


def test_clean_signal_after_evidence_passes():
    ev = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"), pd.Timestamp("2024-01-02T14:31:00+00:00"), 99.0)
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"), 100.0, 98.0, "ok", (ev,))

    assert audit.audit_signals([sig]) == []


def test_fractal_confirm_not_strictly_after_pivot_caught():
    f = FakeFractal("top", pd.Timestamp("2024-01-02T14:31:00+00:00"), pd.Timestamp("2024-01-02T14:31:00+00:00"), 100.0)

    assert any(x.level == "error" for x in audit.audit_fractals([f], None))


def test_signal_before_evidence_confirm_caught():
    ev = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"), pd.Timestamp("2024-01-02T14:35:00+00:00"), 99.0)
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:32:00+00:00"), 100.0, 98.0, "lookahead", (ev,))

    assert any("lookahead" in x.message for x in audit.audit_signals([sig]) if x.level == "error")


def test_strategy_signal_without_evidence_caught():
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"), 100.0, 98.0, "no-evidence", (), "strategy")

    assert any("unverifiable" in x.message for x in audit.audit_signals([sig]))


def test_monkey_signal_skips_evidence_check():
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"), 100.0, 98.0, "monkey", (), "monkey")

    assert audit.audit_signals([sig]) == []


def test_trade_without_matching_entry_signal_caught():
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:31:00+00:00"), 100.0, 98.0, "ok", (), "system")
    tr = FakeTrade(pd.Timestamp("2024-01-02T14:32:00+00:00"), pd.Timestamp("2024-01-02T14:40:00+00:00"), pd.Timestamp("2024-01-02T14:30:00+00:00"), "third_buy")

    assert any("matching entry signal" in x.message for x in audit.audit_trades([tr], [sig]))


def test_assert_no_lookahead_raises_on_planted_future():
    ev = FakeFractal("bottom", pd.Timestamp("2024-01-02T14:30:00+00:00"), pd.Timestamp("2024-01-02T14:35:00+00:00"), 99.0)
    sig = FakeSignal("third_buy", pd.Timestamp("2024-01-02T14:32:00+00:00"), 100.0, 98.0, "x", (ev,))

    with pytest.raises(AssertionError, match="lookahead audit failed"):
        assert_no_lookahead(signals=[sig])
